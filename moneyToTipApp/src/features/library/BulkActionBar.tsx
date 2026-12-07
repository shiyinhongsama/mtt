import Button from "../../components/ui/Button";
import styles from "./BulkActionBar.module.css";

export type BulkTarget = "active" | "pending" | "flagged" | "suspended";

const actions: { target: BulkTarget; label: string }[] = [
  { target: "active", label: "设为复习中" },
  { target: "pending", label: "移到待确认" },
  { target: "flagged", label: "标记需修正" },
  { target: "suspended", label: "设为已暂停" },
];

export default function BulkActionBar({ count, pendingTarget, onAction, onClear }: {
  count: number;
  pendingTarget: BulkTarget | null;
  onAction: (target: BulkTarget) => void;
  onClear: () => void;
}) {
  if (count === 0) return null;
  return (
    <section className={styles.bar} aria-label="批量操作">
      <strong>已选 {count} 项</strong>
      <Button variant="ghost" disabled={pendingTarget !== null} onClick={onClear}>取消选择</Button>
      <div className={styles.actions} aria-busy={pendingTarget !== null}>
        {actions.map((action) => (
          <Button
            key={action.target}
            variant={action.target === "active" ? "primary" : "secondary"}
            disabled={pendingTarget !== null}
            onClick={() => onAction(action.target)}
          >
            {action.label}
          </Button>
        ))}
      </div>
      {pendingTarget !== null && <span className={styles.pending} role="status">正在保存批量修改…</span>}
    </section>
  );
}
