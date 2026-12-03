import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App as AntdApp } from "antd";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ApprovalCard from "./ApprovalCard";
import { agentApi } from "../api";
import type { AgentApproval } from "../types";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, agentApi: { decideApproval: vi.fn() } };
});

const api = agentApi as unknown as { decideApproval: ReturnType<typeof vi.fn> };

const approval: AgentApproval = {
  id: 3, run_id: 11, action: "questions_set_status",
  args: { question_ids: [5], status: "active" },
  preview: { status: "active", count: 1, missing: [], unchanged: 0,
    changes: [{ question_id: 5, before: { status: "pending" }, after: { status: "active" } }] },
  payload_hash: "a".repeat(64), risk: "R2", status: "pending",
  expires_at: null, decided_by: null, decided_at: null, created_at: "2026-12-03T00:00:00Z",
};

function renderCard(onDecided = vi.fn()) {
  render(<AntdApp><ApprovalCard approval={approval} onDecided={onDecided} /></AntdApp>);
  return onDecided;
}

beforeEach(() => vi.clearAllMocks());

describe("ApprovalCard", () => {
  it("renders the diff and payload hash", () => {
    renderCard();
    expect(screen.getByText("需要审批")).toBeInTheDocument();
    expect(screen.getByText(/题目 #5/)).toBeInTheDocument();
    expect(screen.getByText('"pending"')).toBeInTheDocument();
    expect(screen.getByText('"active"')).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`hash ${"a".repeat(16)}`))).toBeInTheDocument();
  });

  it("approves through the api and reports the new state", async () => {
    api.decideApproval.mockResolvedValue({ approval: { ...approval, status: "approved" }, run: {} });
    const onDecided = renderCard();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "批准执行" }));
    await waitFor(() => expect(api.decideApproval).toHaveBeenCalledWith(3, "approve"));
    expect(onDecided).toHaveBeenCalledWith(expect.objectContaining({ status: "approved" }));
  });

  it("surfaces api failures without hiding the card", async () => {
    api.decideApproval.mockRejectedValue(new Error("审批已处理"));
    renderCard();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /拒\s*绝/ }));
    await waitFor(() => expect(api.decideApproval).toHaveBeenCalledWith(3, "reject"));
    expect(screen.getByText("需要审批")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "批准执行" })).toBeEnabled();
  });
});
