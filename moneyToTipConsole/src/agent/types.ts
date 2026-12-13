/** Agent Console 类型：与 moneyToTip/mtt/agent_runtime 的 API 响应一一对应。 */

export type SessionMode = "auto" | "chat" | "manage" | "research" | "generate";
export type RunStatus = "queued" | "running" | "waiting_approval" | "succeeded" | "failed" | "cancelled";
export type ApprovalStatus = "pending" | "approved" | "rejected" | "expired" | "applied";

export interface AgentSession {
  id: number;
  title: string;
  mode: SessionMode;
  bank_id: number | null;
  summary: string;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface MessagePart {
  type: "text" | "artifact";
  text?: string;
  artifact_id?: number;
  filename?: string;
  download_url?: string;
}

export interface AgentMessage {
  id: number;
  session_id: number;
  run_id: number | null;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  parts: MessagePart[];
  client_message_id: string | null;
  status: string;
  created_at: string;
}

export interface RunUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

export interface SideEffect {
  tool: string;
  risk: string;
  ok: boolean;
  approval_id?: number;
  applied?: Record<string, unknown>;
  rejected?: boolean;
  expired?: boolean;
}

export interface RunResult {
  message_id: number | null;
  intent: string;
  route_error: string;
  side_effects: SideEffect[];
  artifacts: { artifact_id: number; filename: string; download_url: string }[];
  stop_reason: string;
}

export interface AgentRun {
  id: number;
  session_id: number;
  status: RunStatus;
  intent: string;
  mode: SessionMode;
  model: string;
  max_steps: number;
  step_count: number;
  usage: RunUsage;
  result: RunResult;
  error: { code?: string; message?: string };
  cancel_requested: boolean;
  deadline_at: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AgentApproval {
  id: number;
  run_id: number;
  action: string;
  args: Record<string, unknown>;
  preview: Record<string, unknown>;
  payload_hash: string;
  risk: string;
  status: ApprovalStatus;
  expires_at: string | null;
  decided_by: number | null;
  decided_at: string | null;
  created_at: string;
}

export interface AgentArtifact {
  id: number;
  type: string;
  filename: string;
  mime: string;
  size: number;
  sha256: string;
  download_url: string;
  created_at: string;
}

export interface AgentDocument {
  id: number;
  title: string;
  mime: string;
  raw_artifact_id: number;
  current_version_id: number;
  status: "ready" | "needs_ocr" | "failed" | "queued";
  block_count: number;
  quality_report: { pages?: number; empty_or_image_pages?: number[]; needs_ocr?: boolean };
  created_at: string;
  updated_at: string;
}

export interface AgentCandidate {
  id: number;
  run_id: number;
  document_version_id: number;
  block_id: number;
  bank_id: number | null;
  question: {
    stem: string;
    answer: string;
    qtype: "choice" | "blank" | "judge" | "qa" | "scenario";
    options: string[];
    explanation: string;
    source: string;
    tags: string[];
    difficulty: number;
  };
  evidence_quote: string;
  locator: { page?: number; line_start?: number; line_end?: number; heading_path?: string[]; block_id?: number; paragraph?: number; table?: number; row?: number };
  duplicate_reason: string;
  status: "draft" | "needs_fix" | "rejected" | "accepted";
  accepted_question_id: number | null;
  created_at: string;
  updated_at: string;
}

export interface AgentStep {
  id: number;
  seq: number;
  type: "route" | "model" | "tool" | "approval";
  tool: string;
  args_summary: Record<string, unknown>;
  artifact_id: number | null;
  status: string;
  duration_ms: number | null;
  error: string;
  created_at: string;
}

export interface RunTimeline {
  run: AgentRun;
  steps: AgentStep[];
  events: { id: number; type: string; data: Record<string, unknown>; created_at: string }[];
}

export interface ModelStatus {
  configured: boolean;
  base_url: string;
  model: string;
  structured_mode: string;
  generation_max_count?: number;
  document_max_upload_bytes?: number;
}

export interface ModelTestReport {
  ok: boolean;
  ping: { ok: boolean; model?: string; latency_ms?: number; error?: string };
  structured: { ok: boolean; intent?: string; confidence?: number; error?: string };
  tools: { ok: boolean; tool?: string; error?: string };
}

export const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  queued: "排队中", running: "运行中", waiting_approval: "等待审批",
  succeeded: "已完成", failed: "失败", cancelled: "已取消",
};

export const RUN_STATUS_COLORS: Record<RunStatus, string> = {
  queued: "default", running: "processing", waiting_approval: "warning",
  succeeded: "success", failed: "error", cancelled: "default",
};

export const MODE_LABELS: Record<SessionMode, string> = {
  auto: "自动", chat: "闲聊", manage: "题库管理", research: "研究", generate: "出题",
};

export const APPROVAL_STATUS_LABELS: Record<ApprovalStatus, string> = {
  pending: "待审批", approved: "已批准", rejected: "已拒绝", expired: "已过期", applied: "已应用",
};

export const TOOL_LABELS: Record<string, string> = {
  banks_list: "列出题库", banks_create: "创建题库", banks_rename: "重命名题库", banks_export: "导出题库",
  questions_search: "检索题目", questions_get: "读取题目", questions_create: "创建题目",
  questions_update: "修改题目", questions_set_status: "设置题目状态",
  categories_tree: "分类树", categories_create: "创建分类",
  transfer_import_preview: "导入预览", transfer_import_apply: "应用导入",
};
