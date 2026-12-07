import { LockOutlined, ReadOutlined, SafetyCertificateOutlined, UserOutlined } from "@ant-design/icons";
import { App as AntdApp, Button, Form, Input, Typography } from "antd";
import { useState } from "react";
import { api, setToken } from "../api";
import styles from "./LoginPage.module.css";

/** 管理端登录：账号密码（仅管理员），签发 API token */
export default function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const { message } = AntdApp.useApp();
  const [busy, setBusy] = useState(false);

  const submit = async (values: { username: string; password: string }) => {
    setBusy(true);
    try {
      const r = await api<{ token: string; role: string }>("/identity/login", {
        method: "POST",
        body: values,
      });
      if (r.role !== "admin") throw new Error("管理端仅管理员可登录");
      setToken(r.token);
      message.success("欢迎回来");
      onSuccess();
    } catch (e) {
      message.error(e instanceof Error ? e.message : "登录失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className={styles.page}>
      <section className={styles.brandPanel}>
        <div className={styles.brandMark}><ReadOutlined /></div>
        <Typography.Text className={styles.eyebrow}>MONEY TO TIP · CONSOLE</Typography.Text>
        <Typography.Title className={styles.title}>把内容整理好，<br />把记忆留下来。</Typography.Title>
        <Typography.Paragraph className={styles.description}>
          题库、资料与智能体工作区，一处完成管理和审核。
        </Typography.Paragraph>
        <div className={styles.feature}><SafetyCertificateOutlined />账号隔离 · 数据可备份 · 操作可审计</div>
      </section>
      <section className={styles.card}>
        <div className={styles.cardHeader}>
          <Typography.Title level={2} className={styles.cardTitle}>欢迎回来</Typography.Title>
          <Typography.Text type="secondary">使用管理员账号进入管理端</Typography.Text>
        </div>
        <Form layout="vertical" onFinish={submit} requiredMark={false} size="large">
          <Form.Item name="username" label="用户名"
            rules={[{ required: true, message: "请输入用户名" }]}>
            <Input prefix={<UserOutlined />} placeholder="管理员用户名" autoComplete="username" />
          </Form.Item>
          <Form.Item name="password" label="密码"
            rules={[{ required: true, message: "请输入密码" }]}>
            <Input.Password prefix={<LockOutlined />} placeholder="密码"
              autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={busy} className={styles.submit}>
            登 录
          </Button>
        </Form>
        <p className={styles.footer}>Small tips, big steps.</p>
      </section>
    </main>
  );
}
