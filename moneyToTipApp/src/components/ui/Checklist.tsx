import styles from "./Checklist.module.css";

export interface ChecklistOption { value: string; label: string }

export default function Checklist({ legend, options, selected, onToggle, emptyText = "暂无可选项" }: {
  legend: string;
  options: ChecklistOption[];
  selected: Set<string>;
  onToggle: (value: string) => void;
  emptyText?: string;
}) {
  return (
    <fieldset className={styles.fieldset}>
      <legend>{legend}</legend>
      <div className={styles.options}>
        {options.length === 0 ? <span className={styles.empty}>{emptyText}</span> : options.map((option) => (
          <label key={option.value} className={styles.option}>
            <input type="checkbox" checked={selected.has(option.value)} onChange={() => onToggle(option.value)} />
            <span>{option.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
