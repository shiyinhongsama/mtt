import { App as AntdApp } from "antd";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { Question } from "../types";
import QuestionsPage from "./QuestionsPage";

vi.mock("@uiw/react-md-editor", () => ({ default: () => <div data-testid="markdown-editor" /> }));

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, api: vi.fn() };
});

const apiMock = api as unknown as ReturnType<typeof vi.fn>;

function question(id: number, stem: string): Question {
  return { id, stem, answer: "答案", qtype: "blank", options: [], explanation: "解析",
    source: "test.md", tags: ["Java"], difficulty: 3, status: "pending", category_id: null, bank_id: 2 };
}

beforeEach(() => {
  vi.clearAllMocks();
  apiMock.mockImplementation(async (path: string) => {
    if (path === "/questions/banks" || path === "/questions/categories/tree") return [];
    if (path.startsWith("/questions?")) {
      return { total: 30, items: [question(1, "事务与隔离"), question(2, "锁与可见性")] };
    }
    if (path === "/questions/bulk-status") {
      return { changed_ids: [1], unchanged_ids: [], failures: [] };
    }
    throw new Error(`Unexpected API: ${path}`);
  });
});

it("selects a row and sends an explicit bulk activation", async () => {
  const user = userEvent.setup();
  render(<AntdApp><QuestionsPage initialStatus="pending" /></AntdApp>);

  await user.click(await screen.findByRole("checkbox", { name: "选择事务与隔离" }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent("已选 1 项");
  await user.click(screen.getByRole("button", { name: /确认.*恢复入队/ }));

  const body = apiMock.mock.calls.find(([path]) => path === "/questions/bulk-status")?.[1]?.body;
  expect(body).toMatchObject({ ids: [1], all_filtered: false, target_status: "active", source_status: "pending" });
});

it("selects all filtered results and excludes an individual row", async () => {
  const user = userEvent.setup();
  render(<AntdApp><QuestionsPage initialStatus="pending" /></AntdApp>);

  await user.click(await screen.findByRole("button", { name: "选择全部筛选结果（30 道）" }));
  await user.click(screen.getByRole("checkbox", { name: "选择锁与可见性" }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent("已选 29 项");
  await user.click(screen.getByRole("button", { name: "批量暂停" }));

  const body = apiMock.mock.calls.find(([path]) => path === "/questions/bulk-status")?.[1]?.body;
  expect(body).toMatchObject({
    ids: [], all_filtered: true, excluded_ids: [2], target_status: "suspended", source_status: "pending",
  });
}, 20_000);
