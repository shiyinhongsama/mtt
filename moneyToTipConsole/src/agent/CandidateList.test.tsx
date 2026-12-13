import { App as AntdApp } from "antd";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { agentApi } from "./api";
import type { AgentCandidate } from "./types";
import CandidateList from "./CandidateList";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    agentApi: {
      listCandidates: vi.fn(),
      acceptCandidate: vi.fn(),
      editCandidate: vi.fn(),
      rejectCandidate: vi.fn(),
    },
  };
});

const api = agentApi as unknown as Record<string, ReturnType<typeof vi.fn>>;
const candidate: AgentCandidate = {
  id: 1,
  run_id: 11,
  document_version_id: 3,
  block_id: 2,
  bank_id: null,
  question: {
    stem: "start() 和 run() 的区别？",
    answer: "start() 创建新线程",
    qtype: "qa",
    options: [],
    explanation: "线程创建方式不同。",
    source: "Java 教程 · 第 1 页",
    tags: ["Java"],
    difficulty: 2,
  },
  evidence_quote: "start() 创建新线程",
  locator: { page: 1, block_id: 2 },
  duplicate_reason: "",
  status: "draft",
  accepted_question_id: null,
  created_at: "2026-12-13T00:00:00Z",
  updated_at: "2026-12-13T00:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  api.listCandidates.mockResolvedValue([candidate]);
  api.acceptCandidate.mockResolvedValue({ candidate: { ...candidate, status: "accepted" }, question: { id: 42, status: "pending" } });
  api.editCandidate.mockResolvedValue(candidate);
});

it("accepts a valid candidate as pending and opens its question link", async () => {
  const user = userEvent.setup();
  const onChanged = vi.fn();
  render(<AntdApp><CandidateList runId={11} onChanged={onChanged} /></AntdApp>);

  await user.click(await screen.findByRole("button", { name: /接受/ }));
  expect(api.acceptCandidate).toHaveBeenCalledWith(1);
  expect(onChanged).toHaveBeenCalled();
});

it("edits candidate evidence before saving", async () => {
  const user = userEvent.setup();
  render(<AntdApp><CandidateList runId={11} /></AntdApp>);

  await user.click(await screen.findByRole("button", { name: /编辑/ }));
  const evidence = screen.getByLabelText(/原文证据/);
  await user.clear(evidence);
  await user.type(evidence, "start() 创建新线程");
  await user.click(screen.getByRole("button", { name: "保存修改" }));

  expect(api.editCandidate).toHaveBeenCalledWith(1, expect.objectContaining({ evidence_quote: "start() 创建新线程" }));
});
