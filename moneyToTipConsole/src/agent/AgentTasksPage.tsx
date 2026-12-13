import {
  App as AntdApp, Button, Descriptions, Drawer, Empty, Popconfirm, Select, Table, Tag, Timeline, Typography,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { agentApi } from "../agent/api";
import CandidateList from "./CandidateList";
import { MODE_LABELS, RUN_STATUS_COLORS, RUN_STATUS_LABELS, TOOL_LABELS } from "../agent/types";
import type { AgentRun, RunStatus, RunTimeline } from "../agent/types";
import styles from "./AgentTasksPage.module.css";

const ACTIVE = new Set(["queued", "running", "waiting_approval"]);

function duration(run: AgentRun): string {
  if (!run.started_at) return "—";
  const end = run.finished_at ? new Date(run.finished_at) : new Date();
  const seconds = Math.max(0, Math.round((end.getTime() - new Date(run.started_at).getTime()) / 1000));
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

export default function AgentTasksPage() {
  const { message } = AntdApp.useApp();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const taskId = Number(params.get("task")) || null;

  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [timeline, setTimeline] = useState<RunTimeline | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setRuns(await agentApi.listRuns(status ? { status } : {}));
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [status]);

  const loadTimeline = useCallback(async (id: number) => {
    setDetailLoading(true);
    try {
      setTimeline(await agentApi.timeline(id));
    } catch (e) {
      message.error(e instanceof Error ? e.message : "加载详情失败");
    } finally {
      setDetailLoading(false);
    }
  }, [message]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (taskId != null) void loadTimeline(taskId);
    else setTimeline(null);
  }, [taskId, loadTimeline]);

  const cancel = async (run: AgentRun) => {
    try {
      await agentApi.cancelRun(run.id);
      message.info("已请求取消");
      await load();
      if (taskId === run.id) await loadTimeline(run.id);
    } catch (e) {
      message.error(e instanceof Error ? e.message : "取消失败");
    }
  };

  const activeCount = runs.filter((run) => ["queued", "running"].includes(run.status)).length;
  const waitingCount = runs.filter((run) => run.status === "waiting_approval").length;
  const failedCount = runs.filter((run) => run.status === "failed").length;

  return (
    <div className={styles.page}>
      <section className={styles.intro}>
        <div><h2>运行与审批</h2><p>跟踪每个步骤和真实副作用，不让长任务变成黑箱。</p></div>
      </section>
      <section className={styles.summary} aria-label="任务概览">
        <div className={styles.summaryItem}><span>全部任务</span><strong>{runs.length}</strong></div>
        <div className={`${styles.summaryItem} ${styles.active}`}><span>排队 / 运行中</span><strong>{activeCount}</strong></div>
        <div className={`${styles.summaryItem} ${styles.waiting}`}><span>等待审批</span><strong>{waitingCount}</strong></div>
        <div className={`${styles.summaryItem} ${styles.failed}`}><span>失败待处理</span><strong>{failedCount}</strong></div>
      </section>
      <div className={styles.toolbar}>
        <Select value={status} className={styles.statusSelect}
          onChange={(value) => setParams(value ? { status: value } : {})}
          options={[{ value: "", label: "全部状态" },
            ...Object.entries(RUN_STATUS_LABELS).map(([value, label]) => ({ value, label }))]} />
        <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
      </div>
      <Table<AgentRun>
        className={styles.table}
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={runs}
        locale={{ emptyText: <Empty description={error || "还没有任务"}>
          {error && <Button onClick={load}>重试</Button>}
        </Empty> }}
        onRow={(run) => ({ onClick: () => setParams({ ...(status ? { status } : {}), task: String(run.id) }),
          style: { cursor: "pointer" } })}
        scroll={{ x: 900 }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        columns={[
          { title: "任务", dataIndex: "id", width: 80, render: (id: number) => `#${id}` },
          { title: "状态", dataIndex: "status", width: 110,
            render: (value: RunStatus) => <Tag color={RUN_STATUS_COLORS[value]}>{RUN_STATUS_LABELS[value]}</Tag> },
          { title: "模式", dataIndex: "mode", width: 100, render: (value) => MODE_LABELS[value as AgentRun["mode"]] },
          { title: "步骤", dataIndex: "step_count", width: 70, render: (v, run) => `${v}/${run.max_steps}` },
          { title: "Tokens", width: 90, render: (_, run) => run.usage?.total_tokens ?? 0 },
          { title: "耗时", width: 90, render: (_, run) => duration(run) },
          { title: "错误", dataIndex: "error", ellipsis: true,
            render: (value: AgentRun["error"]) => value?.message ? <Typography.Text type="danger">{value.message}</Typography.Text> : "—" },
          { title: "创建时间", dataIndex: "created_at", width: 170,
            render: (value: string) => new Date(value).toLocaleString() },
        ]}
      />

      <Drawer className={styles.detail} width={560} open={taskId != null} onClose={() => setParams(status ? { status } : {})}
        title={timeline ? `任务 #${timeline.run.id}` : "任务详情"} loading={detailLoading}>
        {timeline && (
          <div>
            <Descriptions size="small" column={2} bordered style={{ marginBottom: 16 }}>
              <Descriptions.Item label="状态">
                <Tag color={RUN_STATUS_COLORS[timeline.run.status]}>{RUN_STATUS_LABELS[timeline.run.status]}</Tag>
              </Descriptions.Item>
              <Descriptions.Item label="模型">{timeline.run.model || "—"}</Descriptions.Item>
              <Descriptions.Item label="意图">{timeline.run.intent || "—"}</Descriptions.Item>
              <Descriptions.Item label="耗时">{duration(timeline.run)}</Descriptions.Item>
              <Descriptions.Item label="Tokens">
                {timeline.run.usage.total_tokens}（入 {timeline.run.usage.input_tokens} / 出 {timeline.run.usage.output_tokens}）
              </Descriptions.Item>
              <Descriptions.Item label="步骤">{timeline.run.step_count}/{timeline.run.max_steps}</Descriptions.Item>
            </Descriptions>
            {ACTIVE.has(timeline.run.status) && (
              <Popconfirm title="取消这个任务？已完成的操作不会回滚。" onConfirm={() => cancel(timeline.run)}>
                <Button danger style={{ marginBottom: 16 }}>取消任务</Button>
              </Popconfirm>
            )}
            {timeline.run.error?.message && (
              <Typography.Paragraph type="danger">{timeline.run.error.message}</Typography.Paragraph>
            )}
            {timeline.run.result?.side_effects?.length > 0 && (
              <>
                <Typography.Title level={5}>工具副作用</Typography.Title>
                <Table
                  rowKey={(_, index) => String(index)}
                  size="small" pagination={false} style={{ marginBottom: 16 }}
                  dataSource={timeline.run.result.side_effects}
                  columns={[
                    { title: "工具", render: (_, effect) => TOOL_LABELS[effect.tool] ?? effect.tool },
                    { title: "风险", dataIndex: "risk", width: 60 },
                    { title: "结果", width: 110, render: (_, effect) => effect.ok
                      ? <Tag color="success">{effect.applied ? "已应用" : "成功"}</Tag>
                      : <Tag color={effect.rejected ? "default" : "error"}>{effect.rejected ? "已拒绝" : effect.expired ? "已过期" : "失败"}</Tag> },
                    { title: "资源", render: (_, effect) => {
                      const applied = effect.applied as { confirmed?: number[] } | undefined;
                      return applied?.confirmed ? `题目 ${applied.confirmed.join(", ")}` : "—";
                    } },
                  ]} />
              </>
            )}
            {timeline.run.mode === "generate" && (
              <CandidateList runId={timeline.run.id} onChanged={() => { void loadTimeline(timeline.run.id); }} />
            )}
            <Typography.Title level={5}>步骤</Typography.Title>
            <Table
              rowKey="id" size="small" pagination={false} style={{ marginBottom: 16 }}
              dataSource={timeline.steps}
              columns={[
                { title: "#", dataIndex: "seq", width: 44 },
                { title: "类型", dataIndex: "type", width: 76 },
                { title: "工具/模型", dataIndex: "tool", ellipsis: true,
                  render: (value: string) => TOOL_LABELS[value] ?? value },
                { title: "耗时", dataIndex: "duration_ms", width: 80, render: (v) => v != null ? `${v}ms` : "—" },
                { title: "状态", dataIndex: "status", width: 90,
                  render: (value: string) => <Tag color={value === "succeeded" ? "success" : value === "failed" ? "error" : "default"}>{value}</Tag> },
              ]} />
            <Typography.Title level={5}>事件时间线</Typography.Title>
            <Timeline
              items={timeline.events.map((event) => ({
                key: event.id,
                color: event.type === "error" ? "red" : event.type === "message.completed" ? "green" : "blue",
                children: (
                  <div>
                    <Typography.Text strong>{event.type}</Typography.Text>
                    <Typography.Text type="secondary" style={{ marginLeft: 8, fontSize: 12 }}>
                      {new Date(event.created_at).toLocaleTimeString()}
                    </Typography.Text>
                    <details className={styles.debug}>
                      <summary>查看事件数据</summary>
                      <pre>{JSON.stringify(event.data, null, 1).slice(0, 300)}</pre>
                    </details>
                  </div>
                ),
              }))} />
          </div>
        )}
      </Drawer>
    </div>
  );
}
