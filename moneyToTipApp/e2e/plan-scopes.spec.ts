import { api, expect, login, test } from "./fixtures";

test("multi-bank and tag plans share the same scope in UI, due queue and daily progress", async ({ page }) => {
  await login(page);
  const bank = await api(page, "/questions/banks", { method: "POST", body: { name: "第二题库" } });
  const bankId = (await bank.json()).id;
  const java = await api(page, "/questions", {
    method: "POST",
    body: { stem: "Java 中 start 与 run 的区别", answer: "start 创建新线程", qtype: "qa", source: "Java API", tags: ["Java", "多线程"], status: "active" },
  });
  const python = await api(page, "/questions", {
    method: "POST",
    body: { stem: "Python 中 join 的作用", answer: "连接元素", qtype: "blank", source: "Python API", tags: ["Python"], status: "active" },
  });
  const javaId = (await java.json()).id;
  const pythonId = (await python.json()).id;

  const tagPlan = await api(page, "/plans", {
    method: "POST",
    body: { name: "Java 标签计划", scope_type: "tag", tags: ["Java"], daily_goal: 1 },
  });
  expect(tagPlan.status()).toBe(201);
  const tagPlanId = (await tagPlan.json()).id;

  const bankPlan = await api(page, "/plans", {
    method: "POST",
    body: { name: "多题库计划", scope_type: "bank", bank_ids: [1, bankId], daily_goal: 2 },
  });
  expect(bankPlan.status()).toBe(201);

  await page.goto("./#/plans");
  await expect(page.getByText("Java 标签计划")).toBeVisible();
  await expect(page.getByText("多题库计划")).toBeVisible();
  await expect(page.getByText("标签：Java")).toBeVisible();
  await expect(page.getByText("2 个题库")).toBeVisible();

  const due = await api(page, "/reviews/due?scope_type=tag&tags=Java");
  const dueIds = (await due.json()).map((item: { id: number }) => item.id);
  expect(dueIds).toContain(javaId);
  expect(dueIds).not.toContain(pythonId);

  const reviewed = await api(page, "/reviews", {
    method: "POST",
    body: { question_id: javaId, client_id: "e2e-tag-scope", correct: true, rating: "good", plan_id: tagPlanId },
  });
  expect(reviewed.status()).toBe(201);
  const plans = await (await api(page, "/plans")).json();
  const current = plans.find((item: { id: number }) => item.id === tagPlanId);
  expect(current.today_done).toBe(1);
  expect(current.goal_met).toBe(true);

  const token = await page.evaluate(() => localStorage.getItem("mtt_token"));
  const outside = await page.request.fetch("/api/v1/reviews", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    data: { question_id: pythonId, client_id: "e2e-tag-outside", correct: true, rating: "good", plan_id: tagPlanId },
  });
  expect(outside.status()).toBe(409);
});
