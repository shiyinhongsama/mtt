import { App as AntdApp } from "antd";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { Question } from "../types";
import QuestionModal from "./QuestionModal";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, api: vi.fn() };
});

vi.mock("@uiw/react-md-editor", () => ({
  default: ({ value, onChange, placeholder }: {
    value?: string; onChange?: (v?: string) => void; placeholder?: string;
  }) => (
    <textarea
      aria-label="markdown-editor"
      placeholder={placeholder}
      value={value ?? ""}
      onChange={(event) => onChange?.(event.target.value)}
    />
  ),
}));

const apiMock = api as unknown as ReturnType<typeof vi.fn>;

function question(overrides: Partial<Question>): Question {
  return {
    id: 1, stem: "题干", answer: "答案", qtype: "choice", options: ["A", "B"],
    explanation: "", source: "test.md", tags: [], difficulty: 3, status: "pending",
    category_id: null, bank_id: null, ...overrides,
  };
}

function renderModal(q: Question | null) {
  return render(<AntdApp><QuestionModal open question={q} onClose={() => {}} onSaved={() => {}} /></AntdApp>);
}

beforeEach(() => {
  apiMock.mockReset();
  apiMock.mockResolvedValue([]);
});

afterEach(() => vi.clearAllMocks());

it("renders an option editor and clickable answers for choice questions", async () => {
  const user = userEvent.setup();
  apiMock.mockResolvedValue({});
  renderModal(null);

  expect(await screen.findByLabelText("选项 1")).toBeInTheDocument();
  await user.type(screen.getAllByLabelText("markdown-editor")[0], "什么是 happens-before？");
  await user.type(screen.getByLabelText("选项 1"), "A 选项");
  await user.type(screen.getByLabelText("选项 2"), "B 选项");
  await user.click(screen.getByRole("button", { name: /添加选项/ }));
  expect(await screen.findByLabelText("选项 3")).toBeInTheDocument();

  await user.click(await screen.findByText("A. A 选项"));
  const footerButtons = Array.from(document.querySelectorAll('.ant-modal-footer button')) as HTMLButtonElement[];
  const okButton = footerButtons.find((button) => button.textContent?.replace(/\s/g, '') === '保存');
  if (!okButton) throw new Error('modal footer save button not found');
  await user.click(okButton);

  await waitFor(() => expect(apiMock).toHaveBeenCalled());
  await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/questions", expect.objectContaining({
    method: "POST",
    body: expect.objectContaining({ qtype: "choice", options: ["A 选项", "B 选项"], answer: "A 选项" }),
  })));
}, 20_000);

it("uses a plain answer input for blank questions", async () => {
  renderModal(question({ qtype: "blank", options: [] }));

  expect(await screen.findByPlaceholderText("填入唯一可接受的答案")).toBeInTheDocument();
  expect(screen.queryByLabelText("选项 1")).not.toBeInTheDocument();
}, 20_000);

it("uses judge buttons for judge questions", async () => {
  renderModal(question({ qtype: "judge", options: [] }));

  expect(await screen.findByText("对")).toBeInTheDocument();
  expect(screen.queryByLabelText("选项 1")).not.toBeInTheDocument();
}, 20_000);

it("uses a markdown editor for qa answers", async () => {
  renderModal(question({ qtype: "qa", options: [] }));

  const editors = await screen.findAllByLabelText("markdown-editor");
  expect(editors.length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByLabelText("选项 1")).not.toBeInTheDocument();
}, 20_000);
