import { App as AntdApp, Alert, Button, Card, Descriptions, Space, Tag, Typography } from "antd";
import { ExperimentOutlined } from "@ant-design/icons";
import { useCallback, useEffect, useState } from "react";
import { agentApi } from "../agent/api";
import type { ModelStatus, ModelTestReport } from "../agent/types";
import styles from "./AgentModelsPage.module.css";

function Capability({ title, result, detail }: {
  title: string;
  result: { ok: boolean; error?: string } | undefined;
  detail?: string;
}) {
  if (!result) return <Card size="small" title={title}><Typography.Text type="secondary">未测试</Typography.Text></Card>;
  return (
    <Card size="small" title={<Space>{title}{result.ok ? <Tag color="success">正常</Tag> : <Tag color="error">失败</Tag>}</Space>}>
      {result.ok
        ? <Typography.Text type="secondary">{detail ?? "连接正常"}</Typography.Text>
        : <Typography.Text type="danger">{result.error}</Typography.Text>}
    </Card>
  );
}

/** 模型与服务（P0）：环境配置只读 + 真实连接测试；Key 只在服务端环境变量，永不显示。 */
export default function AgentModelsPage() {
  const { message } = AntdApp.useApp();
  const [status, setStatus] = useState<ModelStatus | null>(null);
  const [error, setError] = useState("");
  const [report, setReport] = useState<ModelTestReport | null>(null);
  const [testing, setTesting] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      setStatus(await agentApi.modelStatus());
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载失败");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const test = async () => {
    setTesting(true);
    try {
      const result = await agentApi.modelTest();
      setReport(result);
      if (!result.ok) message.warning("部分能力未通过，请检查模型配置");
    } catch (e) {
      message.error(e instanceof Error ? e.message : "测试失败");
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <h2>模型与服务</h2>
        <p>查看当前服务配置，并通过真实请求验证模型是否具备 Agent 所需能力。</p>
      </header>
      <Typography.Paragraph type="secondary">
        模型通过服务端环境变量配置（MTT_MODEL_API_KEY / MTT_MODEL_BASE_URL / MTT_MODEL_NAME），
        密钥只保存在服务器，不进入浏览器、数据库或日志。这里只读展示配置并做真实连接测试。
      </Typography.Paragraph>
      {error && <Alert className={styles.alert} type="error" message={error} action={<Button size="small" onClick={load}>重试</Button>}
        style={{ marginBottom: 16 }} />}
      {status && !status.configured && (
        <Alert className={styles.alert} type="warning" showIcon style={{ marginBottom: 16 }}
          message="未检测到 MTT_MODEL_API_KEY"
          description={
            <div style={{ fontSize: 13, lineHeight: 1.8 }}>
              在项目根目录（与 docker-compose.yml 同级）的 <code>.env</code> 里配置后，执行
              <code> docker compose up -d </code> 重建容器——<b>restart 不会重读 .env</b>。
              另外 shell 里 <code>export</code> 的同名变量优先级高于 .env，可用
              <code> docker compose exec moneytotip printenv MTT_MODEL_API_KEY </code>
              确认容器内是否真的拿到了值（有值则本页刷新后应显示已配置）。
            </div>
          } />
      )}
      <Card className={styles.configCard} title="当前配置" style={{ marginBottom: 16 }}>
        <Descriptions column={1} size="small">
          <Descriptions.Item label="状态">
            {status?.configured ? <Tag color="success">已配置</Tag> : <Tag color="warning">未配置 Key</Tag>}
          </Descriptions.Item>
          <Descriptions.Item label="接口地址">{status?.base_url ?? "—"}</Descriptions.Item>
          <Descriptions.Item label="模型">{status?.model ?? "—"}</Descriptions.Item>
          <Descriptions.Item label="结构化输出模式">{status?.structured_mode ?? "—"}</Descriptions.Item>
        </Descriptions>
      </Card>
      <div className={styles.testBar}>
        <Button type="primary" icon={<ExperimentOutlined />} loading={testing}
          disabled={status?.configured === false} onClick={test}>运行连接测试</Button>
        {status?.configured === false && <Typography.Text type="secondary">请先在服务端配置 MTT_MODEL_API_KEY</Typography.Text>}
      </div>
      <div className={styles.capabilities}>
        <Capability title="基础连通" result={report?.ping}
          detail={report?.ping ? `模型 ${report.ping.model} · ${report.ping.latency_ms}ms` : undefined} />
        <Capability title="结构化输出（意图路由）" result={report?.structured}
          detail={report?.structured ? `意图 ${report.structured.intent} · 置信度 ${report.structured.confidence}` : undefined} />
        <Capability title="工具调用" result={report?.tools}
          detail={report?.tools ? `成功发起 ${report.tools.tool} 调用` : undefined} />
      </div>
    </div>
  );
}
