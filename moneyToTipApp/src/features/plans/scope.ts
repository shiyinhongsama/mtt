import type { Plan } from "../../api/types";

export function planScopeText(plan: Plan): string {
  const type = plan.scope_type ?? (plan.bank_id !== null ? "bank" : "all");
  if (type === "bank") {
    const count = plan.bank_ids?.length ?? (plan.bank_id !== null ? 1 : 0);
    return count > 0 ? `${count} 个题库` : "题库范围未设置";
  }
  if (type === "category") return `${plan.category_ids?.length ?? 0} 个分类（含后代）`;
  if (type === "tag") {
    const tags = plan.tags ?? [];
    return tags.length > 0 ? `标签：${tags.join(" / ")}` : "标签范围未设置";
  }
  return "全部题库";
}
