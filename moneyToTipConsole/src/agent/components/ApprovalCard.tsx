import { App as AntdApp, Button, Card, Descriptions, Space, Tag, Typography } from "antd";
import { useState } from "react";
import { agentApi } from "../api";
import { APPROVAL_STATUS_LABELS, TOOL_LABELS } from "../types";
import type { AgentApproval } from "../types";

function ChangeDiff({ change }: { change: Record<string, unknown> }) {
  const before = (change.before ?? {}) as Record<string, unknown>;
  const after = (change.after ?? {}) as Record<string, unknown>;
  const fields = Array.from(new Set([...Object.keys(before), ...Object.keys(after)]));
  return (
    <div style={{ marginBottom: 8 }}>
      {change.question_id != null && <Typography.Text strong>题目 #{String(change.question_id)}</Typography.Text>}
      {fields.map((field) => (
        <div key={field} style={{ fontSize: 12, fontFamily: "monospace", lineHeight: 1.7 }}>
          <Typography.Text type="secondary">{field}: </Typography.Text>
          <Typography.Text delete type="danger">{JSON.stringify(before[field] ?? "")}</Typography.Text>
          <span style={{ margin: "0 6px" }}>→</span>
          <Typography.Text type="success">{JSON.stringify(after[field] ?? "")}</Typography.Text>
        </div>
      ))}
    </div>
  );
}

function Preview({ approval }: { approval: AgentApproval }) {
  const preview = approval.preview ?? {};
  if (Array.isArray(preview.changes)) {
    return (
      <div>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          共 {String(preview.count ?? preview.changes.length)} 项变更
          {Array.isArray(preview.missing) && preview.missing.length > 0 && `，${preview.missing.length} 项找不到`}
        </Typography.Text>
        <div style={{ marginTop: 8, maxHeight: 220, overflow: "auto" }}>
          {(preview.changes as Record<string, unknown>[]).slice(0, 10).map((change, index) => (
            <ChangeDiff key={index} change={change} />
          ))}
        </div>
      </div>
    );
  }
  if (preview.before || preview.after) return <ChangeDiff change={preview} />;
  if (preview.report) {
    const report = preview.report as Record<string, unknown>;
    return (
      <Descriptions size="small" column={2} style={{ fontSize: 12 }}>
        <Descriptions.Item label="文件">{String(preview.filename ?? "")}</Descriptions.Item>
        <Descriptions.Item label="目标题库">{String(preview.bank ?? "")}</Descriptions.Item>
        <Descriptions.Item label="将新增">{String(report.to_create ?? 0)}</Descriptions.Item>
        <Descriptions.Item label="重复">{String(report.duplicates ?? 0)}</Descriptions.Item>
        <Descriptions.Item label="无效行">{Array.isArray(report.invalid) ? report.invalid.length : 0}</Descriptions.Item>
        <Descriptions.Item label="待修正">{Array.isArray(report.needs_review) ? report.needs_review.length : 0}</Descriptions.Item>
      </Descriptions>
    );
  }
  return <Typography.Text type="secondary">无预览详情</Typography.Text>;
}

/** 审批卡片：展示不可变 diff 与 payload hash；只有服务端返回成功才更新状态。 */
export default function ApprovalCard({ approval, onDecided }: {
  approval: AgentApproval;
  onDecided: (approval: AgentApproval) => void;
}) {
  const { message } = AntdApp.useApp();
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const pending = approval.status === "pending";

  const decide = async (decision: "approve" | "reject") => {
    setBusy(decision);
    try {
      const result = await agentApi.decideApproval(approval.id, decision);
      onDecided(result.approval);
      if (result.approval.status === "expired") {
        message.warning("审批已过期或资源已变化，请让 Agent 重新预览");
      } else {
        message.success(decision === "approve" ? "已批准，等待执行" : "已拒绝");
      }
    } catch (error) {
      message.error(error instanceof Error ? error.message : "操作失败");
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card size="small" data-testid={`approval-${approval.id}`}
      title={<Space size={8}><span>需要审批</span><Tag color="orange">{approval.risk}</Tag>
        <span>{TOOL_LABELS[approval.action] ?? approval.action}</span></Space>}
      extra={<Tag>{APPROVAL_STATUS_LABELS[approval.status]}</Tag>}
      style={{ borderColor: pending ? "#d4a017" : undefined, marginTop: 8 }}>
      <Preview approval={approval} />
      <div style={{ marginTop: 8, fontSize: 11, color: "#8a8478", fontFamily: "monospace" }}>
        hash {approval.payload_hash.slice(0, 16)}… · 任务 #{approval.run_id}
      </div>
      {pending && (
        <Space style={{ marginTop: 12 }}>
          <Button type="primary" size="small" loading={busy === "approve"} disabled={busy !== null}
            onClick={() => decide("approve")}>批准执行</Button>
          <Button size="small" danger loading={busy === "reject"} disabled={busy !== null}
            onClick={() => decide("reject")}>拒绝</Button>
        </Space>
      )}
    </Card>
  );
}
