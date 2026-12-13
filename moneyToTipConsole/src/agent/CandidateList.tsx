import { App as AntdApp, Alert, Button, Card, Form, Input, InputNumber, Modal, Select, Tag, Typography } from "antd";
import { CheckOutlined, CloseOutlined, EditOutlined, LinkOutlined } from "@ant-design/icons";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { agentApi } from "../agent/api";
import type { AgentCandidate } from "../agent/types";
import styles from "./CandidateList.module.css";

const STATUS_LABELS: Record<AgentCandidate["status"], string> = {
  draft: "可接受", needs_fix: "需修正", rejected: "已拒绝", accepted: "已接受",
};

export default function CandidateList({ runId, onChanged }: { runId: number; onChanged?: () => void }) {
  const { message } = AntdApp.useApp();
  const [items, setItems] = useState<AgentCandidate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<AgentCandidate | null>(null);
  const [form] = Form.useForm();

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setItems(await agentApi.listCandidates(runId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载候选题失败");
    } finally {
      setLoading(false);
    }
  }, [runId]);

  useEffect(() => { void load(); }, [load]);

  const decide = async (candidate: AgentCandidate, action: "accept" | "reject") => {
    try {
      await (action === "accept" ? agentApi.acceptCandidate(candidate.id) : agentApi.rejectCandidate(candidate.id));
      message.success(action === "accept" ? "已接受为待确认题" : "已拒绝候选");
      await load();
      onChanged?.();
    } catch (reason) {
      message.error(reason instanceof Error ? reason.message : "操作失败");
    }
  };

  const openEditor = (candidate: AgentCandidate) => {
    setEditing(candidate);
    form.setFieldsValue({
      ...candidate.question,
      options: candidate.question.options.join("\n"),
      tags: candidate.question.tags.join(", "),
      evidence_quote: candidate.evidence_quote,
    });
  };

  const save = async () => {
    if (!editing) return;
    const values = await form.validateFields();
    try {
      await agentApi.editCandidate(editing.id, {
        ...values,
        options: String(values.options || "").split("\n").map((item: string) => item.trim()).filter(Boolean),
        tags: String(values.tags || "").split(",").map((item: string) => item.trim()).filter(Boolean),
      });
      message.success("已保存修改");
      setEditing(null);
      await load();
      onChanged?.();
    } catch (reason) {
      message.error(reason instanceof Error ? reason.message : "保存失败");
    }
  };

  if (loading) return <Card loading />;
  if (error) return <Alert type="error" message={error} action={<Button onClick={load}>重试</Button>} />;
  if (items.length === 0) return null;

  return (
    <section className={styles.section} aria-labelledby="candidate-title">
      <div className={styles.heading}>
        <Typography.Title level={5} id="candidate-title">候选面试题（{items.length}）</Typography.Title>
        <Typography.Text type="secondary">核对证据后接受为待确认题</Typography.Text>
      </div>
      <div className={styles.list}>
        {items.map((candidate) => {
          const question = candidate.question;
          return (
            <Card key={candidate.id} size="small" className={styles.card}>
              <div className={styles.cardHeader}>
                <Tag color={candidate.status === "draft" ? "success" : candidate.status === "needs_fix" ? "warning" : "default"}>
                  {STATUS_LABELS[candidate.status]}
                </Tag>
                <Typography.Text type="secondary">{question.qtype} · 难度 {question.difficulty}</Typography.Text>
              </div>
              <Typography.Text strong className={styles.stem}>{question.stem}</Typography.Text>
              <Typography.Paragraph className={styles.answer}><b>答案：</b>{question.answer}</Typography.Paragraph>
              {question.explanation && <Typography.Paragraph className={styles.explanation}>{question.explanation}</Typography.Paragraph>}
              <Typography.Text type="secondary" className={styles.source}>{question.source}</Typography.Text>
              {candidate.duplicate_reason && <Alert type="warning" showIcon message={candidate.duplicate_reason} className={styles.warning} />}
              <details className={styles.evidence}>
                <summary>查看原文证据</summary>
                <p>{candidate.evidence_quote}</p>
              </details>
              <div className={styles.actions}>
                {candidate.accepted_question_id ? (
                  <Link to="/questions?status=pending" className={styles.questionLink}>
                    <LinkOutlined />已入待确认 #{candidate.accepted_question_id}
                  </Link>
                ) : (
                  <>
                    <Button size="small" icon={<EditOutlined />} onClick={() => openEditor(candidate)}>编辑</Button>
                    {candidate.status === "draft" && <Button size="small" type="primary" icon={<CheckOutlined />} onClick={() => decide(candidate, "accept")}>接受</Button>}
                    {candidate.status !== "rejected" && <Button size="small" danger icon={<CloseOutlined />} onClick={() => decide(candidate, "reject")}>拒绝</Button>}
                  </>
                )}
              </div>
            </Card>
          );
        })}
      </div>
      <Modal
        title="编辑候选题"
        open={editing !== null}
        onOk={save}
        onCancel={() => setEditing(null)}
        okText="保存修改"
        cancelText="取消"
        width={680}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item name="stem" label="题面" rules={[{ required: true, message: "请输入题面" }]}>
            <Input.TextArea rows={3} />
          </Form.Item>
          <Form.Item name="answer" label="标准答案" rules={[{ required: true, message: "请输入答案" }]}>
            <Input.TextArea rows={2} />
          </Form.Item>
          <div className={styles.formGrid}>
            <Form.Item name="qtype" label="题型">
              <Select options={["choice", "blank", "judge", "qa", "scenario"].map((value) => ({ value, label: value }))} />
            </Form.Item>
            <Form.Item name="difficulty" label="难度">
              <InputNumber min={1} max={5} />
            </Form.Item>
          </div>
          <Form.Item name="options" label="选项（每行一个，选择题答案必须与一项完全一致）">
            <Input.TextArea rows={3} />
          </Form.Item>
          <Form.Item name="explanation" label="讲解">
            <Input.TextArea rows={2} />
          </Form.Item>
          <Form.Item name="source" label="来源" rules={[{ required: true, message: "请输入来源" }]}>
            <Input />
          </Form.Item>
          <Form.Item name="tags" label="标签（逗号分隔）">
            <Input />
          </Form.Item>
          <Form.Item name="evidence_quote" label="原文证据（必须是文档块中的连续原文）" rules={[{ required: true, message: "请填写原文证据" }]}>
            <Input.TextArea rows={3} />
          </Form.Item>
        </Form>
      </Modal>
    </section>
  );
}
