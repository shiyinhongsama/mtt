import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Question } from "../api/types";
import { EmptyState, ErrorState, Skeleton } from "../components/ui/Feedback";
import BulkActionBar, { type BulkTarget } from "../features/library/BulkActionBar";
import QuestionEditorSheet from "../features/library/QuestionEditorSheet";
import QuestionList from "../features/library/QuestionList";
import Button from "../components/ui/Button";
import Checklist from "../components/ui/Checklist";
import styles from "./LibraryPage.module.css";

interface BulkFailure { id: number; stem: string; reason: string }
interface BulkResult {
  changed_ids: number[];
  unchanged_ids: number[];
  failures: BulkFailure[];
}

const PAGE_SIZE = 20;
const resultLabels: Record<BulkTarget, string> = {
  active: "已设为复习中",
  pending: "已移到待确认",
  flagged: "已标记需修正",
  suspended: "已暂停",
};

export default function LibraryPage({ initialStatus = "" }: { initialStatus?: string }) {
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const categoryId = searchParams.get("category_id") ?? "";
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState(initialStatus);
  const [selectedTags, setSelectedTags] = useState<Set<string>>(new Set());
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [allFiltered, setAllFiltered] = useState(false);
  const [excluded, setExcluded] = useState<Set<number>>(new Set());
  const [editing, setEditing] = useState<Question | null>(null);
  const [notice, setNotice] = useState("");
  const [failures, setFailures] = useState<BulkFailure[]>([]);
  const tagKey = [...selectedTags].sort();
  const tagOptions = useQuery({ queryKey: ["questions", "tags"], queryFn: () => api<string[]>("/questions/tags"), retry: false });
  const questions = useQuery({
    queryKey: ["questions", "library", search, status, page, categoryId, tagKey],
    queryFn: () => {
      const params = new URLSearchParams({ status, q: search, page: String(page), page_size: String(PAGE_SIZE), ...(categoryId ? { category_id: categoryId } : {}) });
      for (const tag of tagKey) params.append("tags", tag);
      return api<{ total: number; items: Question[] }>(`/questions?${params}`);
    },
    retry: false,
  });
  const bulk = useMutation({
    mutationFn: (target: BulkTarget) => api<BulkResult>("/questions/bulk-status", {
      method: "POST",
      body: {
        ids: allFiltered ? [] : [...selected],
        all_filtered: allFiltered,
        excluded_ids: allFiltered ? [...excluded] : [],
        source_status: status,
        q: search,
        bank_id: null,
        category_id: categoryId ? Number(categoryId) : null,
        qtype: null,
        difficulty: null,
        target_status: target,
        tags: tagKey,
      },
    }),
    onSuccess: (result, target) => {
      const changed = result.changed_ids.length;
      setNotice(result.changed_ids.length === 0 && result.unchanged_ids.length > 0
        ? "所选题目已处于目标状态"
        : `${changed} 道${resultLabels[target]}${result.failures.length ? `，${result.failures.length} 道未处理` : ""}`);
      setFailures(result.failures);
      clearSelection();
      queryClient.invalidateQueries({ queryKey: ["questions"] });
    },
    onError: (error) => {
      setNotice(error.message);
      setFailures([]);
    },
  });

  function clearSelection() {
    setSelected(new Set());
    setAllFiltered(false);
    setExcluded(new Set());
  }

  const isSelected = (id: number) => allFiltered ? !excluded.has(id) : selected.has(id);
  const items = questions.data?.items ?? [];
  const selectedCount = allFiltered
    ? Math.max(0, (questions.data?.total ?? 0) - excluded.size)
    : selected.size;
  const pageAllSelected = items.length > 0 && items.every((question) => isSelected(question.id));
  const visibleSelected = new Set(items.filter((question) => isSelected(question.id)).map((question) => question.id));

  const toggle = (id: number) => {
    if (allFiltered) {
      setExcluded((current) => {
        const next = new Set(current);
        if (next.has(id)) next.delete(id); else next.add(id);
        return next;
      });
    } else {
      setSelected((current) => {
        const next = new Set(current);
        if (next.has(id)) next.delete(id); else next.add(id);
        return next;
      });
    }
  };

  const togglePage = () => {
    const ids = items.map((question) => question.id);
    if (allFiltered) {
      setExcluded((current) => {
        const next = new Set(current);
        for (const id of ids) {
          if (pageAllSelected) next.add(id); else next.delete(id);
        }
        return next;
      });
    } else {
      setSelected((current) => {
        const next = new Set(current);
        for (const id of ids) {
          if (pageAllSelected) next.delete(id); else next.add(id);
        }
        return next;
      });
    }
  };

  return (
    <main className={styles.page}>
      <header className={styles.header}><div><p>CONTENT LIBRARY</p><h1>题库</h1></div><span>{questions.data?.total ?? "—"} 道</span></header>
      <div className={styles.toolbar}>
        <label className={styles.search}><span className="sr-only">搜索题目</span><input type="search" aria-label="搜索题目" placeholder="搜索题面、答案或标签" value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); clearSelection(); }} /></label>
        <label><span className="sr-only">状态</span><select aria-label="状态" value={status} onChange={(event) => { setStatus(event.target.value); setPage(1); clearSelection(); }}><option value="">全部状态</option><option value="pending">待确认</option><option value="active">复习中</option><option value="flagged">需修正</option><option value="suspended">已暂停</option></select></label>
      </div>
      <details className={styles.tagFilter}>
        <summary>标签（{selectedTags.size}）</summary>
        <div className={styles.tagOptions}>
          {tagOptions.isError ? (
            <div role="alert">标签加载失败 <Button variant="ghost" onClick={() => tagOptions.refetch()}>重试</Button></div>
          ) : (
            <Checklist legend="按标签筛选（任一命中）" options={(tagOptions.data ?? []).map((tag) => ({ value: tag, label: tag }))} selected={selectedTags} onToggle={(tag) => {
              setSelectedTags((current) => {
                const next = new Set(current);
                if (next.has(tag)) next.delete(tag); else next.add(tag);
                return next;
              });
              setPage(1);
              clearSelection();
            }} emptyText={tagOptions.isLoading ? "加载标签中…" : "题目还没有标签"} />
          )}
        </div>
      </details>
      <p className={styles.hint}>可跨页选择，或一次选择全部筛选结果；暂停题目不会删除学习历史。</p>
      {notice && <div className={styles.notice} role="status"><span>{notice}</span><button onClick={() => setNotice("")} aria-label="关闭提示">×</button>{failures.length > 0 && <details className={styles.failures}><summary>查看未处理原因</summary><ul>{failures.map((failure) => <li key={failure.id}>{failure.stem || `题目 #${failure.id}`}：{failure.reason}</li>)}</ul></details>}</div>}
      {questions.isError ? <ErrorState message={questions.error.message} onRetry={() => questions.refetch()} /> : questions.isLoading || !questions.data ? <Skeleton lines={5} /> : questions.data.items.length === 0 ? <EmptyState title="没有匹配的题目" description="调整搜索或状态筛选，也可以先导入新题。" /> : <>
        <div className={styles.selectionControls}>
          <label><input type="checkbox" aria-label="全选本页" checked={pageAllSelected} onChange={togglePage} />全选本页</label>
          {!allFiltered ? <Button variant="ghost" onClick={() => { setAllFiltered(true); setSelected(new Set()); setExcluded(new Set()); }}>选择筛选出的全部 {questions.data.total} 道</Button> : <span className={styles.allFiltered}>已选择全部筛选结果，可取消个别题目</span>}
        </div>
        <QuestionList items={questions.data.items} selected={visibleSelected} onSelect={toggle} onEdit={setEditing} />
        <BulkActionBar count={selectedCount} pendingTarget={bulk.isPending ? bulk.variables ?? null : null} onClear={clearSelection} onAction={(target) => bulk.mutate(target)} />
        <div className={styles.pagination}><button disabled={page === 1} onClick={() => setPage((value) => value - 1)}>上一页</button><span>第 {page} 页</span><button disabled={page * PAGE_SIZE >= questions.data.total} onClick={() => setPage((value) => value + 1)}>下一页</button></div>
      </>}
      {editing && <QuestionEditorSheet question={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); queryClient.invalidateQueries({ queryKey: ["questions"] }); }} />}
    </main>
  );
}
