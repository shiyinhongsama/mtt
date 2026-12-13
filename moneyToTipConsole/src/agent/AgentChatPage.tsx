import {
  App as AntdApp, Button, Drawer, Empty, Grid, Input, List, Modal, Popconfirm, Select, Space, Spin, Tag, Typography,
} from "antd";
import { MenuOutlined, PlusOutlined, SendOutlined, StopOutlined, UploadOutlined } from "@ant-design/icons";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import Md from "../components/Md";
import { agentApi, newClientMessageId } from "../agent/api";
import DocumentGenerateModal from "./DocumentGenerateModal";
import type { RunEvent } from "../agent/api";
import { useRunEvents } from "../agent/useRunEvents";
import ApprovalCard from "../agent/components/ApprovalCard";
import { MODE_LABELS, RUN_STATUS_COLORS, RUN_STATUS_LABELS } from "../agent/types";
import type { AgentApproval, AgentMessage, AgentRun, AgentSession, SessionMode } from "../agent/types";
import styles from "./AgentChatPage.module.css";

const ACTIVE_STATUSES = new Set(["queued", "running", "waiting_approval"]);

export default function AgentChatPage() {
  const { message } = AntdApp.useApp();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const sessionId = Number(params.get("session")) || null;

  const [sessions, setSessions] = useState<AgentSession[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [sessionsError, setSessionsError] = useState("");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [search, setSearch] = useState("");

  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [messagesLoading, setMessagesLoading] = useState(false);
  const [messagesError, setMessagesError] = useState("");
  const [activeRun, setActiveRun] = useState<AgentRun | null>(null);
  const [approvals, setApprovals] = useState<AgentApproval[]>([]);
  const [streamNonce, setStreamNonce] = useState(0);

  const [input, setInput] = useState("");
  const [mode, setMode] = useState<SessionMode>("manage");
  const [sending, setSending] = useState(false);
  const [retryDraft, setRetryDraft] = useState("");
  const [generateOpen, setGenerateOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<AgentSession | null>(null);
  const [renameValue, setRenameValue] = useState("");

  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const bottomRef = useRef<HTMLDivElement>(null);
  const current = sessions.find((s) => s.id === sessionId) ?? null;

  const loadSessions = useCallback(async (selectFirst = false) => {
    setSessionsLoading(true);
    setSessionsError("");
    try {
      const list = await agentApi.listSessions();
      setSessions(list);
      if (selectFirst && list.length > 0) setParams({ session: String(list[0].id) });
    } catch (error) {
      setSessionsError(error instanceof Error ? error.message : "加载失败");
    } finally {
      setSessionsLoading(false);
    }
  }, [setParams]);

  const loadMessages = useCallback(async (id: number) => {
    setMessagesError("");
    try {
      setMessages(await agentApi.listMessages(id));
    } catch (error) {
      setMessagesError(error instanceof Error ? error.message : "加载失败");
    }
  }, []);

  const loadApprovals = useCallback(async () => {
    try {
      setApprovals(await agentApi.listApprovals("pending"));
    } catch {
      /* 审批列表失败不阻塞对话 */
    }
  }, []);

  useEffect(() => { void loadSessions(true); }, [loadSessions]);
  useEffect(() => { void loadApprovals(); }, [loadApprovals]);

  useEffect(() => {
    if (sessionId == null) { setMessages([]); return; }
    setMessagesLoading(true);
    loadMessages(sessionId).finally(() => setMessagesLoading(false));
  }, [sessionId, loadMessages]);

  const refreshRun = useCallback(async (runId: number) => {
    try {
      const run = await agentApi.getRun(runId);
      setActiveRun(run);
      return run;
    } catch {
      return null;
    }
  }, []);

  const onStreamEvent = useCallback((event: RunEvent) => {
    if (event.type === "message.completed" || event.type === "tool.completed") {
      if (sessionId != null) void loadMessages(sessionId);
    }
    if (event.type === "approval.required") void loadApprovals();
  }, [sessionId, loadMessages, loadApprovals]);

  const onStreamClose = useCallback(async () => {
    if (activeRun) {
      const run = await refreshRun(activeRun.id);
      if (run?.status === "failed") message.error(run.error?.message ?? "运行失败");
    }
    if (sessionId != null) void loadMessages(sessionId);
    void loadApprovals();
  }, [activeRun, refreshRun, sessionId, loadMessages, loadApprovals, message]);

  useRunEvents(activeRun && ACTIVE_STATUSES.has(activeRun.status) ? activeRun.id : null, streamNonce, {
    onEvent: onStreamEvent,
    onClose: () => { void onStreamClose(); },
  });

  useEffect(() => { bottomRef.current?.scrollIntoView({ block: "end" }); }, [messages, activeRun?.status]);

  const send = async (content: string) => {
    const text = content.trim();
    if (!text || sending) return;
    setSending(true);
    setRetryDraft("");
    try {
      let target = sessionId;
      if (target == null) {
        const created = await agentApi.createSession({ title: text.slice(0, 24), mode });
        await loadSessions();
        setParams({ session: String(created.id) });
        target = created.id;
      }
      const result = await agentApi.postMessage(target, { client_message_id: newClientMessageId(), content: text });
      setInput("");
      setActiveRun(result.run);
      await loadMessages(target);
      setStreamNonce((n) => n + 1);
    } catch (error) {
      setRetryDraft(text);
      message.error(error instanceof Error ? error.message : "发送失败，请重试");
    } finally {
      setSending(false);
    }
  };

  const stop = async () => {
    if (!activeRun) return;
    try {
      const run = await agentApi.cancelRun(activeRun.id);
      setActiveRun(run);
      message.info(run.status === "cancelled" ? "已取消" : "将在当前步骤结束后停止");
    } catch (error) {
      message.error(error instanceof Error ? error.message : "取消失败");
    }
  };

  const createSession = async () => {
    try {
      const created = await agentApi.createSession({ title: "新对话", mode });
      await loadSessions();
      setParams({ session: String(created.id) });
      setDrawerOpen(false);
    } catch (error) {
      message.error(error instanceof Error ? error.message : "创建失败");
    }
  };

  const archive = async (session: AgentSession) => {
    try {
      await agentApi.patchSession(session.id, { archived: true });
      await loadSessions();
      if (sessionId === session.id) setParams({});
    } catch (error) {
      message.error(error instanceof Error ? error.message : "归档失败");
    }
  };

  const rename = async () => {
    if (!renameTarget || !renameValue.trim()) return;
    try {
      await agentApi.patchSession(renameTarget.id, { title: renameValue.trim() });
      setRenameTarget(null);
      await loadSessions();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "重命名失败");
    }
  };

  const pendingApprovals = activeRun
    ? approvals.filter((a) => a.run_id === activeRun.id && a.status === "pending")
    : [];

  const sessionList = (
    <div className={styles.sessionPanel}>
      <Space className={styles.newSession}>
        <Button type="primary" icon={<PlusOutlined />} onClick={createSession} block>新建对话</Button>
      </Space>
      <Input.Search placeholder="搜索会话" allowClear className={styles.search}
        onChange={(e) => setSearch(e.target.value)} />
      {sessionsLoading ? <Spin style={{ marginTop: 32 }} /> : sessionsError ? (
        <Empty description={sessionsError}>
          <Button size="small" onClick={() => loadSessions()}>重试</Button>
        </Empty>
      ) : (
        <List
          className={styles.sessionList}
          size="small"
          dataSource={sessions.filter((s) => !search || s.title.includes(search))}
          locale={{ emptyText: <Empty description="还没有会话，点击新建开始" /> }}
          renderItem={(session) => (
            <List.Item
              className={`${styles.sessionItem} ${session.id === sessionId ? styles.selected : ""}`}
              onClick={() => { setParams({ session: String(session.id) }); setDrawerOpen(false); setActiveRun(null); }}
            >
              <div style={{ width: "100%" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <Typography.Text ellipsis style={{ maxWidth: 150 }} strong={session.id === sessionId}>
                    {session.title || `会话 #${session.id}`}
                  </Typography.Text>
                  <Tag style={{ marginInlineEnd: 0 }}>{MODE_LABELS[session.mode]}</Tag>
                </div>
                {session.id === sessionId && (
                  <Space size={4} style={{ marginTop: 6 }}>
                    <Button type="link" size="small" onClick={(e) => { e.stopPropagation(); setRenameTarget(session); setRenameValue(session.title); }}>重命名</Button>
                    <Popconfirm title="归档这个会话？" onConfirm={() => archive(session)}>
                      <Button type="link" size="small" danger onClick={(e) => e.stopPropagation()}>归档</Button>
                    </Popconfirm>
                  </Space>
                )}
              </div>
            </List.Item>
          )}
        />
      )}
    </div>
  );

  return (
    <div className={styles.workspace}>
      {!isMobile && (
        <aside className={styles.sessionPanel}>
          {sessionList}
        </aside>
      )}
      <div className={styles.conversation}>
        <div className={styles.conversationHeader}>
          {isMobile && <Button icon={<MenuOutlined />} onClick={() => setDrawerOpen(true)}>会话</Button>}
          <Typography.Text strong className={styles.conversationTitle}>{current?.title || "智能体对话"}</Typography.Text>
          {activeRun && (
            <Tag color={RUN_STATUS_COLORS[activeRun.status]} data-testid="run-status">
              {RUN_STATUS_LABELS[activeRun.status]}
              {activeRun.step_count > 0 && ` · ${activeRun.step_count} 步`}
              {activeRun.usage?.total_tokens > 0 && ` · ${activeRun.usage.total_tokens} tokens`}
            </Tag>
          )}
          {activeRun && ACTIVE_STATUSES.has(activeRun.status) && (
            <Button size="small" icon={<StopOutlined />} onClick={stop}>停止</Button>
          )}
          {activeRun?.status === "failed" && (
            <Button size="small" onClick={() => { setInput(retryDraft); setActiveRun(null); }}>编辑后重发</Button>
          )}
        </div>
        {activeRun?.status === "failed" && (
          <Typography.Text type="danger" className={styles.runError}>
            {activeRun.error?.message ?? "运行失败"}（{activeRun.error?.code}）；已完成的操作不会自动回滚。
          </Typography.Text>
        )}

        <div className={styles.messageList} data-testid="message-list">
          {messagesLoading ? <Spin style={{ display: "block", marginTop: 48, textAlign: "center" }} />
            : messagesError ? (
              <Empty description={messagesError}>
                <Button onClick={() => sessionId != null && loadMessages(sessionId)}>重试</Button>
              </Empty>
            ) : messages.length === 0 && !activeRun ? (
              <Empty className={styles.empty} description="从一个真实任务开始，让 Agent 帮你整理题库">
                <div className={styles.suggestions}>
                  {["列出我的题库", "检查待确认题目", "找出重复或需要修正的题"].map((suggestion) => (
                    <Button key={suggestion} onClick={() => setInput(suggestion)}>{suggestion}</Button>
                  ))}
                </div>
              </Empty>
            ) : (
              messages.map((item) => (
                <div key={item.id} className={`${styles.message} ${item.role === "user" ? styles.user : ""}`}>
                  <div className={styles.bubble}>
                    {item.role === "user"
                      ? <Typography.Text style={{ color: "inherit", whiteSpace: "pre-wrap" }}>{item.content}</Typography.Text>
                      : <Md>{item.content}</Md>}
                    {item.parts.filter((p) => p.type === "artifact").map((part) => (
                      <Button key={part.artifact_id} size="small" style={{ marginTop: 8 }} icon={<SendOutlined />}
                        href={part.download_url} target="_blank">下载 {part.filename}</Button>
                    ))}
                  </div>
                </div>
              ))
            )}
          {activeRun && ACTIVE_STATUSES.has(activeRun.status) && (
            <Typography.Text className={styles.processing}>
              {activeRun.status === "waiting_approval" ? "等待你审批后继续…" : "正在处理…"}
            </Typography.Text>
          )}
          {pendingApprovals.map((approval) => (
            <ApprovalCard key={approval.id} approval={approval}
              onDecided={() => { void loadApprovals(); setStreamNonce((n) => n + 1); }} />
          ))}
          <div ref={bottomRef} />
        </div>

        <div className={styles.composer}>
          <div className={styles.composerToolbar}>
            <div className={styles.modeActions}>
              <Select value={mode} onChange={setMode} className={styles.modeSelect}
                options={Object.entries(MODE_LABELS).map(([value, label]) => ({ value, label }))} />
              <Button icon={<UploadOutlined />} onClick={() => setGenerateOpen(true)}>文档出题</Button>
            </div>
            <span className={styles.composerHint}>Enter 发送 · Shift+Enter 换行</span>
          </div>
          <div className={styles.composerInput}>
            <Input.TextArea
              value={input}
              className={styles.messageInput}
              onChange={(e) => setInput(e.target.value)}
              placeholder="输入消息，Enter 发送，Shift+Enter 换行"
              autoSize={{ minRows: 2, maxRows: 6 }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(input); }
              }}
            />
            <Button type="primary" icon={<SendOutlined />} loading={sending} className={styles.sendButton}
              disabled={!input.trim()} onClick={() => send(input)}>发送</Button>
          </div>
        </div>
      </div>
      <Drawer placement="left" open={drawerOpen} onClose={() => setDrawerOpen(false)} width={280}
        className={styles.sessionDrawer}>
        {sessionList}
      </Drawer>
      <DocumentGenerateModal open={generateOpen} onClose={() => setGenerateOpen(false)}
        onStarted={(run) => { setGenerateOpen(false); navigate(`/agent/tasks?task=${run.id}`); }} />
      <Modal title="重命名会话" open={renameTarget !== null} onOk={rename}
        onCancel={() => setRenameTarget(null)} okText="保存" cancelText="取消">
        <Input value={renameValue} onChange={(e) => setRenameValue(e.target.value)}
          onPressEnter={rename} placeholder="会话名称" />
      </Modal>
    </div>
  );
}
