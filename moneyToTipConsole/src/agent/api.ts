/** Agent API 客户端：REST 复用管理端 api()；SSE 用 fetch 流手动解析（EventSource 不能带 Authorization 头）。 */

import { api, AuthError, clearToken, getToken } from "../api";
import type {
  AgentApproval,
  AgentArtifact,
  AgentCandidate,
  AgentDocument,
  AgentMessage,
  AgentRun,
  AgentSession,
  ModelStatus,
  ModelTestReport,
  RunTimeline,
  SessionMode,
} from "./types";

export const agentApi = {
  uploadDocument: async (file: File, title = ""): Promise<AgentDocument> => {
    const form = new FormData();
    form.append("file", file);
    if (title) form.append("title", title);
    const response = await fetch("/api/v1/agent/documents", {
      method: "POST",
      headers: { Authorization: `Bearer ${getToken()}` },
      body: form,
    });
    if (response.status === 401) {
      clearToken();
      window.dispatchEvent(new Event("mttc:expired"));
      throw new AuthError("登录已失效，请重新登录");
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = body.detail;
      throw new Error(typeof detail === "string" ? detail : detail?.message ?? "上传失败");
    }
    return body as AgentDocument;
  },
  listDocuments: () => api<AgentDocument[]>("/agent/documents"),
  generateDocument: (id: number, body: { count: number; bank_id: number | null }) =>
    api<{ run: AgentRun; document: AgentDocument }>(`/agent/documents/${id}/generate`, { method: "POST", body }),
  listCandidates: (runId?: number) => api<AgentCandidate[]>(`/agent/candidates${runId ? `?run_id=${runId}` : ""}`),
  editCandidate: (id: number, body: Record<string, unknown>) =>
    api<AgentCandidate>(`/agent/candidates/${id}`, { method: "PATCH", body }),
  acceptCandidate: (id: number) =>
    api<{ candidate: AgentCandidate; question: { id: number; status: string } }>(`/agent/candidates/${id}/accept`, { method: "POST" }),
  rejectCandidate: (id: number) =>
    api<AgentCandidate>(`/agent/candidates/${id}/reject`, { method: "POST" }),
  listSessions: (includeArchived = false) =>
    api<AgentSession[]>(`/agent/sessions?include_archived=${includeArchived}`),
  createSession: (body: { title?: string; mode?: SessionMode; bank_id?: number | null }) =>
    api<AgentSession>("/agent/sessions", { method: "POST", body }),
  getSession: (id: number) => api<AgentSession>(`/agent/sessions/${id}`),
  patchSession: (id: number, body: { title?: string; archived?: boolean }) =>
    api<AgentSession>(`/agent/sessions/${id}`, { method: "PATCH", body }),
  listMessages: (sessionId: number) => api<AgentMessage[]>(`/agent/sessions/${sessionId}/messages`),
  postMessage: (sessionId: number, body: { client_message_id: string; content: string }) =>
    api<{ created: boolean; message: AgentMessage; run: AgentRun }>(
      `/agent/sessions/${sessionId}/messages`, { method: "POST", body }),
  listRuns: (params: { status?: string; session_id?: number } = {}) => {
    const query = new URLSearchParams();
    if (params.status) query.set("status", params.status);
    if (params.session_id) query.set("session_id", String(params.session_id));
    return api<AgentRun[]>(`/agent/runs${query.size ? `?${query}` : ""}`);
  },
  getRun: (id: number) => api<AgentRun>(`/agent/runs/${id}`),
  cancelRun: (id: number) => api<AgentRun>(`/agent/runs/${id}/cancel`, { method: "POST" }),
  timeline: (id: number) => api<RunTimeline>(`/agent/runs/${id}/timeline`),
  listApprovals: (status?: string) =>
    api<AgentApproval[]>(`/agent/approvals${status ? `?status=${status}` : ""}`),
  decideApproval: (id: number, decision: "approve" | "reject") =>
    api<{ approval: AgentApproval; run: AgentRun }>(`/agent/approvals/${id}/${decision}`, { method: "POST" }),
  listArtifacts: (type?: string) => api<AgentArtifact[]>(`/agent/artifacts${type ? `?type=${type}` : ""}`),
  modelStatus: () => api<ModelStatus>("/agent/model/status"),
  modelTest: () => api<ModelTestReport>("/agent/model/test", { method: "POST" }),
};

export interface RunEvent {
  id: number;
  type: string;
  data: Record<string, unknown>;
}

export interface StreamHandlers {
  onEvent: (event: RunEvent) => void;
  onClose: (status: string) => void;
  onError: (error: Error) => void;
}

/** 解析一段 SSE 文本帧：event:/data:/id: 行，忽略 ":" 注释心跳。 */
export function parseSseFrame(frame: string): { event: string; data: string; id: number | null } | null {
  let event = "";
  let data = "";
  let id: number | null = null;
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data += line.slice(5).trim();
    else if (line.startsWith("id:")) {
      const parsed = Number(line.slice(3).trim());
      id = Number.isFinite(parsed) ? parsed : null;
    }
  }
  return event ? { event, data, id } : null;
}

/**
 * 订阅 run 的 SSE 流；返回 Promise 在 close/出错/abort 时结束。
 * 断线重连由调用方用 after=lastEventId 重新调用，前端不猜测服务端状态。
 */
export async function streamRunEvents(
  runId: number,
  handlers: StreamHandlers,
  options: { after?: number; signal?: AbortSignal } = {},
): Promise<void> {
  const after = options.after ?? 0;
  let response: Response;
  try {
    response = await fetch(`/api/v1/agent/runs/${runId}/events?after=${after}`, {
      headers: { Authorization: `Bearer ${getToken()}` },
      signal: options.signal,
    });
  } catch (error) {
    if (options.signal?.aborted) return;
    handlers.onError(new Error("连接中断，正在重连"));
    return;
  }
  if (!response.ok || !response.body) {
    handlers.onError(new Error(`事件流打开失败 (${response.status})`));
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const parsed = parseSseFrame(frame);
        if (!parsed) continue;
        if (parsed.event === "close") {
          const status = (JSON.parse(parsed.data || "{}") as { status?: string }).status ?? "";
          handlers.onClose(status);
          return;
        }
        let data: Record<string, unknown> = {};
        try {
          data = JSON.parse(parsed.data || "{}") as Record<string, unknown>;
        } catch {
          /* 保留空 data，事件类型本身仍有意义 */
        }
        handlers.onEvent({ id: parsed.id ?? 0, type: parsed.event, data });
      }
    }
    // 服务端在 max_seconds 后正常断开（未结束）：交给调用方重连
    handlers.onError(new Error("连接已结束"));
  } catch (error) {
    if (!options.signal?.aborted) handlers.onError(new Error("连接中断，正在重连"));
  } finally {
    reader.releaseLock();
  }
}

/** 生成幂等 client_message_id：同一次发送的重试必须复用同一个。 */
export function newClientMessageId(): string {
  return `c-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}
