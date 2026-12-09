import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Bank, Category, Plan, PlanScopeType } from "../api/types";
import Button from "../components/ui/Button";
import Checklist from "../components/ui/Checklist";
import { EmptyState, ErrorState, Skeleton } from "../components/ui/Feedback";
import { planScopeText } from "../features/plans/scope";
import styles from "./PlansPage.module.css";

const scopeLabels: { value: PlanScopeType; label: string; hint: string }[] = [
  { value: "all", label: "全部题库", hint: "不限制题库、分类或标签" },
  { value: "bank", label: "按题库", hint: "可选择一个或多个题库" },
  { value: "category", label: "按分类", hint: "选择一个或多个分类，包含后代分类" },
  { value: "tag", label: "按标签", hint: "命中任意一个选中标签即可" },
];

function flatten(categories: Category[], depth = 0): { value: string; label: string }[] {
  return categories.flatMap((category) => [
    { value: String(category.id), label: `${"　".repeat(depth)}${category.name}` },
    ...flatten(category.children, depth + 1),
  ]);
}

export default function PlansPage() {
  const queryClient = useQueryClient();
  const plans = useQuery({ queryKey: ["plans"], queryFn: () => api<Plan[]>("/plans"), retry: false });
  const banks = useQuery({ queryKey: ["banks"], queryFn: () => api<Bank[]>("/questions/banks"), retry: false });
  const categories = useQuery({ queryKey: ["categories", "tree"], queryFn: () => api<Category[]>("/questions/categories/tree"), retry: false });
  const tags = useQuery({ queryKey: ["questions", "tags"], queryFn: () => api<string[]>("/questions/tags"), retry: false });
  const active = useQuery({ queryKey: ["plans", "active"], queryFn: () => api<{ plan_ids: number[] }>("/plans/active"), retry: false });
  const [name, setName] = useState("");
  const [scopeType, setScopeType] = useState<PlanScopeType>("all");
  const [bankIds, setBankIds] = useState<Set<string>>(new Set());
  const [categoryIds, setCategoryIds] = useState<Set<string>>(new Set());
  const [selectedTags, setSelectedTags] = useState<Set<string>>(new Set());
  const [goal, setGoal] = useState(10);
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);
  const activeIds = active.data?.plan_ids ?? [];

  const saveActive = useMutation({
    mutationFn: (planIds: number[]) => api<{ plan_ids: number[] }>("/plans/active", {
      method: "PUT", body: { plan_ids: planIds },
    }),
    onSuccess: (result) => queryClient.setQueryData(["plans", "active"], result),
    onError: (error) => setMsg({ text: error.message, err: true }),
  });

  const toggle = (id: number) => {
    const next = activeIds.includes(id) ? activeIds.filter((item) => item !== id) : [...activeIds, id];
    saveActive.mutate(next);
  };

  const toggleSet = (setter: React.Dispatch<React.SetStateAction<Set<string>>>, value: string) => {
    setter((current) => {
      const next = new Set(current);
      if (next.has(value)) next.delete(value); else next.add(value);
      return next;
    });
  };

  const create = async () => {
    if (!name.trim()) {
      setMsg({ text: "给计划起个名字", err: true });
      return;
    }
    if (scopeType === "bank" && bankIds.size === 0) {
      setMsg({ text: "按题库创建时，请至少选择一个题库", err: true });
      return;
    }
    if (scopeType === "category" && categoryIds.size === 0) {
      setMsg({ text: "按分类创建时，请至少选择一个分类", err: true });
      return;
    }
    if (scopeType === "tag" && selectedTags.size === 0) {
      setMsg({ text: "按标签创建时，请至少选择一个标签", err: true });
      return;
    }
    try {
      const plan = await api<Plan>("/plans", {
        method: "POST",
        body: {
          name: name.trim(), scope_type: scopeType,
          bank_id: scopeType === "bank" && bankIds.size === 1 ? Number([...bankIds][0]) : null,
          bank_ids: scopeType === "bank" ? [...bankIds].map(Number) : [],
          category_ids: scopeType === "category" ? [...categoryIds].map(Number) : [],
          tags: scopeType === "tag" ? [...selectedTags] : [],
          daily_goal: Number(goal) || 10,
        },
      });
      await saveActive.mutateAsync([...activeIds, plan.id]);
      await queryClient.invalidateQueries({ queryKey: ["plans"], exact: true });
      setMsg({ text: `计划「${plan.name}」已创建，并加入今日`, err: false });
      setName("");
      setScopeType("all");
      setBankIds(new Set());
      setCategoryIds(new Set());
      setSelectedTags(new Set());
    } catch (error) {
      setMsg({ text: error instanceof Error ? error.message : "创建失败", err: true });
    }
  };

  const remove = async (plan: Plan) => {
    if (!window.confirm(`删除计划「${plan.name}」？（不影响题目与进度）`)) return;
    try {
      await api(`/plans/${plan.id}`, { method: "DELETE" });
      if (activeIds.includes(plan.id)) await saveActive.mutateAsync(activeIds.filter((id) => id !== plan.id));
      await queryClient.invalidateQueries({ queryKey: ["plans"], exact: true });
    } catch (error) {
      setMsg({ text: error instanceof Error ? error.message : "删除失败", err: true });
    }
  };

  if (plans.isLoading || active.isLoading || banks.isLoading || categories.isLoading || tags.isLoading) return <Skeleton lines={5} />;
  if (plans.isError || active.isError || banks.isError || categories.isError || tags.isError) {
    const error = plans.error ?? active.error ?? banks.error ?? categories.error ?? tags.error;
    return <ErrorState message={error?.message ?? "暂时无法加载"} onRetry={() => { plans.refetch(); active.refetch(); banks.refetch(); categories.refetch(); tags.refetch(); }} />;
  }
  if (!plans.data || !active.data) return null;

  return (
    <div>
      <h1 className="view-title">学习计划</h1>
      <p className="plan-hint">每个计划单独复习、单独计进度；今日进度只统计计划范围内的不同题目。</p>
      {plans.data.length === 0 ? <EmptyState title="还没有学习计划" description="设定每日目标，让复习更有节奏。" /> : plans.data.map((plan) => {
        const isCurrent = activeIds.includes(plan.id);
        const percentage = Math.min(100, Math.round(plan.today_done / plan.daily_goal * 100));
        return (
          <div className={`plan-item${isCurrent ? " current" : ""}`} key={plan.id}>
            <div className="plan-head">
              <span className="plan-name">{plan.name}{isCurrent && <span className="plan-badge">当前</span>}{plan.goal_met && <span className="plan-badge met">已达成</span>}</span>
              <span className="plan-scope">{planScopeText(plan)}</span>
            </div>
            <div className="plan-progress"><div className="plan-progress-fill" style={{ width: `${percentage}%` }} /></div>
            <div className="plan-foot">
              <span>今日 {Math.min(plan.today_done, plan.daily_goal)}/{plan.daily_goal} 题</span>
              <span className="li-actions">
                <button disabled={saveActive.isPending} onClick={() => toggle(plan.id)}>{isCurrent ? "退出今日" : "加入今日"}</button>
                <button className="danger" onClick={() => remove(plan)}>删除</button>
              </span>
            </div>
          </div>
        );
      })}
      {activeIds.length > 0 && <div className="li-actions" style={{ margin: "14px 0" }}><button disabled={saveActive.isPending} onClick={() => saveActive.mutate([])}>不用计划（自由刷题）</button></div>}

      <section className={styles.createCard} aria-labelledby="create-plan-title">
        <h2 id="create-plan-title" className={styles.createTitle}>新建计划</h2>
        <div className="field"><label htmlFor="plan-name">计划名称</label><input id="plan-name" value={name} placeholder="如：Java 面试每日十题" onChange={(event) => setName(event.target.value)} /></div>
        <fieldset className={styles.scopeTypes}>
          <legend>计划范围</legend>
          {scopeLabels.map((scope) => (
            <label key={scope.value} className={scopeType === scope.value ? styles.selectedScope : ""}>
              <input type="radio" name="scope-type" value={scope.value} checked={scopeType === scope.value} onChange={() => setScopeType(scope.value)} />
              <span><strong>{scope.label}</strong><small>{scope.hint}</small></span>
            </label>
          ))}
        </fieldset>
        {scopeType === "bank" && <Checklist legend="选择题库（可多选）" options={(banks.data ?? []).map((bank) => ({ value: String(bank.id), label: bank.name }))} selected={bankIds} onToggle={(id) => toggleSet(setBankIds, id)} />}
        {scopeType === "category" && <Checklist legend="选择分类（可多选，包含后代）" options={flatten(categories.data ?? [])} selected={categoryIds} onToggle={(id) => toggleSet(setCategoryIds, id)} />}
        {scopeType === "tag" && <Checklist legend="选择标签（可多选，任一命中）" options={(tags.data ?? []).map((tag) => ({ value: tag, label: tag }))} selected={selectedTags} onToggle={(tag) => toggleSet(setSelectedTags, tag)} />}
        <div className="field"><label>每日目标（题）</label><input type="number" min={1} max={200} value={goal} onChange={(event) => setGoal(Number(event.target.value))} /></div>
        <Button block loading={saveActive.isPending} onClick={create}>创建并加入今日</Button>
        {msg && <div className={`form-msg${msg.err ? " err" : ""}`} role={msg.err ? "alert" : "status"}>{msg.text}</div>}
      </section>
    </div>
  );
}
