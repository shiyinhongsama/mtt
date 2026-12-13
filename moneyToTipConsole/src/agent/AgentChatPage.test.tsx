import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App as AntdApp } from "antd";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AgentChatPage from "./AgentChatPage";
import { agentApi } from "./api";
import type { AgentRun, AgentSession } from "./types";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    agentApi: {
      listSessions: vi.fn(),
      createSession: vi.fn(),
      patchSession: vi.fn(),
      listMessages: vi.fn(),
      postMessage: vi.fn(),
      getRun: vi.fn(),
      cancelRun: vi.fn(),
      listApprovals: vi.fn(),
      modelStatus: vi.fn().mockResolvedValue({ configured: false, base_url: "", model: "fake", structured_mode: "json_object" }),
    },
    streamRunEvents: vi.fn(),
  };
});

const api = agentApi as unknown as Record<string, ReturnType<typeof vi.fn>>;

const session: AgentSession = {
  id: 1, title: "整理题库", mode: "manage", bank_id: null, summary: "",
  archived_at: null, created_at: "2026-12-03T00:00:00Z", updated_at: "2026-12-03T00:00:00Z",
};

function run(status: AgentRun["status"], id = 11): AgentRun {
  return {
    id, session_id: 1, status, intent: "", mode: "manage", model: "fake", max_steps: 8, step_count: 0,
    usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 },
    result: { message_id: null, intent: "", route_error: "", side_effects: [], artifacts: [], stop_reason: "" },
    error: {}, cancel_requested: false, deadline_at: null,
    created_at: "2026-12-03T00:00:00Z", started_at: null, finished_at: null,
  };
}

function renderPage() {
  return render(
    <AntdApp>
      <MemoryRouter initialEntries={["/agent/chat"]}>
        <AgentChatPage />
      </MemoryRouter>
    </AntdApp>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.modelStatus.mockResolvedValue({ configured: false, base_url: "", model: "fake", structured_mode: "json_object" });
  api.listSessions.mockResolvedValue([session]);
  api.listMessages.mockResolvedValue([]);
  api.listApprovals.mockResolvedValue([]);
});

describe("AgentChatPage", () => {
  it("loads sessions and posts a message with an idempotent client id", async () => {
    api.postMessage.mockResolvedValue({
      created: true,
      message: { id: 5, session_id: 1, run_id: 11, role: "user", content: "列出题库", parts: [],
        client_message_id: "x", status: "complete", created_at: "" },
      run: run("queued"),
    });
    renderPage();
    expect((await screen.findAllByText("整理题库")).length).toBeGreaterThan(0);

    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText(/输入消息/), "列出题库");
    await user.click(screen.getByRole("button", { name: /发 送|发送/ }));

    await waitFor(() => expect(api.postMessage).toHaveBeenCalledTimes(1));
    const [sessionId, body] = api.postMessage.mock.calls[0];
    expect(sessionId).toBe(1);
    expect(body.content).toBe("列出题库");
    expect(body.client_message_id).toMatch(/^c-/);
    expect(await screen.findByTestId("run-status")).toHaveTextContent("排队中");
  });

  it("creates a session on first message when none is selected", async () => {
    api.listSessions.mockResolvedValue([]);
    api.createSession.mockResolvedValue({ ...session, id: 9 });
    api.postMessage.mockResolvedValue({ created: true, message: { id: 1 }, run: run("queued") });
    renderPage();
    expect(await screen.findByText(/还没有会话/)).toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText(/输入消息/), "你好");
    await user.click(screen.getByRole("button", { name: /发 送|发送/ }));
    await waitFor(() => expect(api.createSession).toHaveBeenCalled());
    expect(api.createSession.mock.calls[0][0]).toMatchObject({ mode: "manage", title: "你好" });
  });

  it("shows session load errors with a retry action", async () => {
    api.listSessions.mockRejectedValueOnce(new Error("网络不通，稍后再试"));
    renderPage();
    expect(await screen.findByText("网络不通，稍后再试")).toBeInTheDocument();
    api.listSessions.mockResolvedValue([session]);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /重\s*试/ }));
    expect((await screen.findAllByText("整理题库")).length).toBeGreaterThan(0);
  });

  it("cancels an active run from the stop button", async () => {
    api.postMessage.mockResolvedValue({ created: true, message: { id: 1 }, run: run("running") });
    api.cancelRun.mockResolvedValue(run("cancelled"));
    renderPage();
    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText(/输入消息/), "整理");
    await user.click(screen.getByRole("button", { name: /发 送|发送/ }));
    await user.click(await screen.findByRole("button", { name: /停 止|停止/ }));
    await waitFor(() => expect(api.cancelRun).toHaveBeenCalledWith(11));
  });
});
