import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { setToken } from "../api/client";
import PlansPage from "./PlansPage";

const plans = [
  { id: 1, name: "服务端计划", bank_id: null, daily_goal: 10, today_done: 2, goal_met: false, created_at: "2026-11-25" },
  { id: 2, name: "待加入计划", bank_id: null, daily_goal: 5, today_done: 0, goal_met: false, created_at: "2026-11-25" },
];

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

it("uses server preferences instead of a different local selection", async () => {
  setToken("valid");
  localStorage.setItem("mtt_active_plans", "[2]");
  const writes: number[][] = [];
  const user = userEvent.setup();
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url === "/api/v1/plans") return Response.json(plans);
    if (url === "/api/v1/questions/banks") return Response.json([]);
    if (url === "/api/v1/questions/categories/tree") return Response.json([]);
    if (url === "/api/v1/questions/tags") return Response.json([]);
    if (url === "/api/v1/plans/active" && init?.method === "PUT") {
      writes.push(JSON.parse(String(init.body)).plan_ids);
      return Response.json({ plan_ids: writes.at(-1) });
    }
    if (url === "/api/v1/plans/active") return Response.json({ plan_ids: [1] });
    throw new Error(`Unexpected request: ${url}`);
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><PlansPage /></QueryClientProvider>);

  expect(await screen.findByText("服务端计划")).toBeVisible();
  expect(await screen.findByText("当前")).toBeVisible();
  expect(screen.getByText("待加入计划").closest(".plan-item")).not.toHaveClass("current");
  const joinButtons = screen.getAllByRole("button", { name: "加入今日" });
  await user.click(joinButtons[0]);
  expect(writes).toEqual([[1, 2]]);
  expect(localStorage.getItem("mtt_active_plans")).toBe("[2]");
});

it("creates a multi-bank plan and a tag-scoped plan with server payloads", async () => {
  setToken("valid");
  const user = userEvent.setup();
  const bodies: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url === "/api/v1/plans" && init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      bodies.push(body);
      return Response.json({ id: 90 + bodies.length, ...body, today_done: 0, goal_met: false, created_at: "2026-12-08" });
    }
    if (url === "/api/v1/plans" && (!init?.method || init.method === "GET")) return Response.json([]);
    if (url === "/api/v1/questions/banks") return Response.json([
      { id: 1, name: "Java 基础", is_default: false },
      { id: 2, name: "MySQL 进阶", is_default: false },
    ]);
    if (url === "/api/v1/questions/categories/tree") return Response.json([]);
    if (url === "/api/v1/questions/tags") return Response.json(["Java", "多线程"]);
    if (url === "/api/v1/plans/active" && init?.method === "PUT") return Response.json({ plan_ids: JSON.parse(String(init.body)).plan_ids });
    if (url === "/api/v1/plans/active") return Response.json({ plan_ids: [] });
    throw new Error(`Unexpected request: ${url}`);
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><PlansPage /></QueryClientProvider>);

  await user.type(await screen.findByLabelText("计划名称"), "Java 每日十题");
  await user.click(screen.getByRole("radio", { name: /按题库/ }));
  await user.click(screen.getByRole("checkbox", { name: "Java 基础" }));
  await user.click(screen.getByRole("checkbox", { name: "MySQL 进阶" }));
  await user.click(screen.getByRole("button", { name: "创建并加入今日" }));

  expect(bodies[0]).toMatchObject({ scope_type: "bank", bank_ids: [1, 2], category_ids: [], tags: [], daily_goal: 10 });
  await user.type(screen.getByLabelText("计划名称"), "Java 标签计划");
  await user.click(screen.getByRole("radio", { name: /按标签/ }));
  await user.click(screen.getByRole("checkbox", { name: "Java" }));
  await user.click(screen.getByRole("button", { name: "创建并加入今日" }));
  expect(bodies[1]).toMatchObject({ scope_type: "tag", bank_ids: [], category_ids: [], tags: ["Java"] });
});

it("calls them study plans and explains that each plan is reviewed on its own", async () => {
  setToken("valid");
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url === "/api/v1/plans") return Response.json([]);
    if (url === "/api/v1/questions/banks") return Response.json([]);
    if (url === "/api/v1/questions/categories/tree") return Response.json([]);
    if (url === "/api/v1/questions/tags") return Response.json([]);
    if (url === "/api/v1/plans/active") return Response.json({ plan_ids: [] });
    throw new Error(`Unexpected request: ${url}`);
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><PlansPage /></QueryClientProvider>);

  expect(await screen.findByRole("heading", { level: 1, name: "学习计划" })).toBeVisible();
  expect(screen.getByRole("heading", { level: 2, name: "新建计划" })).toBeVisible();
  expect(screen.getByText("每个计划单独复习、单独计进度；今日进度只统计计划范围内的不同题目。")).toBeVisible();
  expect(screen.getByText("还没有学习计划")).toBeVisible();
});
