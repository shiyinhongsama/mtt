import {
  ArrowRightOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  DatabaseOutlined,
  RobotOutlined,
  TrophyOutlined,
} from "@ant-design/icons";
import { Button, Card, Result, Skeleton, Table, Tooltip, Typography } from "antd";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Stats } from "../types";
import styles from "./DashboardPage.module.css";

/** 仪表盘：真实 KPI + 待办 + 快捷工作入口 + 学习分布。 */
export default function DashboardPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setStats(await api<Stats>("/stats"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  if (loading && !stats) {
    return <div className={styles.page}><Skeleton active paragraph={{ rows: 2 }} /><Skeleton active paragraph={{ rows: 5 }} /></div>;
  }
  if (error && !stats) {
    return <Result status="warning" title="仪表盘暂时无法加载" subTitle={error}
      extra={<Button type="primary" onClick={load}>重新加载</Button>} />;
  }
  if (!stats) return null;
  const sc = stats.status_counts;

  const kpi = [
    { title: "在库题目", value: stats.active_questions, icon: <DatabaseOutlined />, tone: "violet" },
    { title: "今日待复习", value: stats.due_today, icon: <ClockCircleOutlined />, tone: "amber" },
    { title: "今日已答", value: stats.reviewed_today, icon: <CheckCircleOutlined />, tone: "green" },
    { title: "稳定复习", value: stats.mature_count, icon: <TrophyOutlined />, tone: "blue" },
  ];

  return (
    <div className={styles.page}>
      <section className={styles.welcome}>
        <div>
          <Typography.Text className={styles.eyebrow}>WORKSPACE OVERVIEW</Typography.Text>
          <Typography.Title className={styles.title}>今天，继续稳稳积累</Typography.Title>
          <Typography.Paragraph className={styles.subtitle}>
            先处理最需要的任务，再让智能体帮你整理下一批内容。
          </Typography.Paragraph>
        </div>
        <div className={styles.quickActions}>
          <Link to="/questions?status=pending"><Button size="large">处理待确认</Button></Link>
          <Link to="/agent/chat"><Button type="primary" size="large" icon={<RobotOutlined />}>打开智能体</Button></Link>
        </div>
      </section>

      <section className={styles.kpiGrid} aria-label="学习概览">
        {kpi.map((item) => (
          <Card key={item.title} className={styles.kpiCard}>
            <div className={`${styles.kpiIcon} ${styles[item.tone]}`}>{item.icon}</div>
            <div className={styles.kpiLabel}>{item.title}</div>
            <div className={styles.kpiValue}>{item.value}</div>
          </Card>
        ))}
      </section>

      <div className={styles.middleGrid}>
        <Card className={styles.panel}>
          <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>NEXT ACTION</span><h2>需要处理</h2></div></div>
          <div className={styles.todoList}>
            <Link to="/questions?status=pending" className={styles.todoItem} aria-label={`预览区待确认：${sc.pending ?? 0} 道`}>
              <span><b>{sc.pending ?? 0}</b> 道待确认题目<small>检查内容后进入复习队列</small></span><ArrowRightOutlined />
            </Link>
            <Link to="/questions?status=flagged" className={styles.todoItem}>
              <span><b>{sc.flagged ?? 0}</b> 道标记待修复<small>修正题面、答案或来源</small></span><ArrowRightOutlined />
            </Link>
            <Link to="/questions?status=suspended" className={styles.todoItem}>
              <span><b>{sc.suspended ?? 0}</b> 道已暂停<small>历史保留，可随时恢复</small></span><ArrowRightOutlined />
            </Link>
          </div>
        </Card>

        <Card className={styles.panel}>
          <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>LAST 30 DAYS</span><h2>近 30 天答题</h2></div></div>
          <div className={styles.heatmap} aria-label="近 30 天答题热力图">
            {stats.heatmap.map((day) => (
              <Tooltip key={day.date} title={`${day.date} · ${day.count} 题`}>
                <div className={`${styles.heatCell} ${styles[`level${Math.min(day.count, 4)}`]}`} />
              </Tooltip>
            ))}
          </div>
          <p className={styles.panelHint}>颜色仅表示真实答题数量；间隔复习比集中突击更重要。</p>
        </Card>
      </div>

      <Card className={styles.tableCard} title="题库概览" size="small">
        <Table
          size="small"
          scroll={{ x: true }}
          rowKey="bank_id"
          dataSource={stats.by_bank}
          pagination={false}
          columns={[
            { title: "题库", dataIndex: "name", width: 220,
              render: (v: string, b) => b.bank_id
                ? <Link to={`/questions?status=active&bank=${b.bank_id}`}>{v}</Link> : v },
            { title: "在库", dataIndex: "total", width: 100 },
            { title: "稳定复习", dataIndex: "mature", width: 110,
              render: (v: number) => <Typography.Text style={{ color: "var(--console-success)" }}>{v}</Typography.Text> },
            { title: "今日待复习", dataIndex: "due", width: 120,
              render: (v: number) => v > 0 ? <Typography.Text style={{ color: "var(--console-accent)" }}>{v}</Typography.Text> : v },
          ]}
        />
      </Card>

      <Card className={styles.tableCard} title="分类掌握" size="small">
        <Table
          size="small"
          scroll={{ x: true }}
          rowKey="category_id"
          dataSource={stats.by_category}
          pagination={false}
          columns={[
            { title: "分类", dataIndex: "name", width: 220 },
            { title: "在库", dataIndex: "total", width: 100 },
            { title: "稳定复习", dataIndex: "mature", width: 110,
              render: (v: number) => <Typography.Text style={{ color: "var(--console-success)" }}>{v}</Typography.Text> },
            { title: "今日待复习", dataIndex: "due", width: 120,
              render: (v: number) => v > 0 ? <Typography.Text style={{ color: "var(--console-accent)" }}>{v}</Typography.Text> : v },
          ]}
        />
      </Card>
    </div>
  );
}
