import { useEffect, useState } from "react";
import { api } from "../api";
import type { QuestionBank } from "../types";

/** 题库下拉选项（与 Markdown 编辑器解耦，供文档出题等轻量页面使用）。 */
export function useBankOptions() {
  const [options, setOptions] = useState<{ value: number; label: string }[]>([]);
  useEffect(() => {
    api<QuestionBank[]>("/questions/banks")
      .then((banks) => setOptions(banks.map((bank) => ({
        value: bank.id, label: bank.is_default ? `${bank.name}（默认）` : bank.name,
      }))))
      .catch(() => undefined);
  }, []);
  return options;
}
