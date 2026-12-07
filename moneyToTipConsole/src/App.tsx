import {
  AppstoreOutlined,
  BellOutlined,
  DashboardOutlined,
  DownOutlined,
  ImportOutlined,
  DatabaseOutlined,
  FolderOutlined,
  LogoutOutlined,
  MenuOutlined,
  ReadOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  TeamOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { Avatar, Badge, Button, Drawer, Dropdown, Grid, Layout, Menu, Typography } from "antd";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { clearToken, getToken } from "./api";
import { agentApi } from "./agent/api";
import LoginPage from "./pages/LoginPage";
import ConsoleRoutes from "./routes";
import styles from "./App.module.css";

type MenuEntry = { key: string; icon?: React.ReactNode; label: string; children?: { key: string; label: string }[] };

const MENU: MenuEntry[] = [
  { key: "dashboard", icon: <DashboardOutlined />, label: "仪表盘" },
  { key: "agent", icon: <RobotOutlined />, label: "智能体", children: [
    { key: "agent/chat", label: "对话" },
    { key: "agent/tasks", label: "任务中心" },
    { key: "agent/settings/models", label: "模型服务" },
  ] },
  { key: "banks", icon: <AppstoreOutlined />, label: "题库" },
  { key: "questions", icon: <DatabaseOutlined />, label: "题目" },
  { key: "categories", icon: <FolderOutlined />, label: "分类" },
  { key: "users", icon: <TeamOutlined />, label: "账户" },
  { key: "data", icon: <SafetyCertificateOutlined />, label: "数据" },
  { key: "anki", icon: <ImportOutlined />, label: "Anki" },
];

const LEAVES = MENU.flatMap((item) => item.children ?? [item]);
const DESCRIPTIONS: Record<string, string> = {
  dashboard: "学习进度、待办与工作区概览",
  "agent/chat": "用自然语言检索、整理和维护题库",
  "agent/tasks": "跟踪运行、审批、产物和失败原因",
  "agent/settings/models": "查看模型配置与真实连接状态",
  banks: "组织学习内容和导入导出",
  questions: "检索、编辑和维护题目",
  categories: "维护题目的层级分类",
  users: "管理账号与访问状态",
  data: "备份、恢复与学习数据主权",
  anki: "迁移 Anki 牌组与学习进度",
};

export default function App() {
  const [logged, setLogged] = useState(Boolean(getToken()));
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const page = LEAVES.find((item) => location.pathname.startsWith(`/${item.key}`))?.key ?? "dashboard";
  const [pendingCount, setPendingCount] = useState(0);

  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;

  useEffect(() => {
    const onExpired = () => setLogged(false);
    window.addEventListener("mttc:expired", onExpired);
    return () => window.removeEventListener("mttc:expired", onExpired);
  }, []);

  useEffect(() => {
    if (!logged) return;
    let stopped = false;
    const load = async () => {
      try {
        const list = await agentApi.listApprovals("pending");
        if (!stopped) setPendingCount(list.length);
      } catch {
        /* 通知角标失败不影响主流程 */
      }
    };
    void load();
    const timer = setInterval(load, 30000);
    return () => { stopped = true; clearInterval(timer); };
  }, [logged]);

  if (!logged) {
    return <LoginPage onSuccess={() => setLogged(true)} />;
  }

  const nav = (key: string) => {
    navigate(`/${key}`);
    setMenuOpen(false);
  };

  const brand = (
    <div className={styles.brand}>
      <span className={styles.brandMark}><ReadOutlined /></span>
      <div>
        <span className={styles.brandName}>忙里偷题</span>
        <span className={styles.brandEn}>MONEY TO TIP · CONSOLE</span>
      </div>
    </div>
  );

  const menuEl = (
    <Menu
      mode={isMobile ? "vertical" : "inline"}
      selectedKeys={[page]}
      onClick={(event) => nav(event.key)}
      className={styles.menu}
      items={MENU.map((item) => ({ key: item.key, icon: item.icon, label: item.label,
        children: item.children?.map((child) => ({ key: child.key, label: child.label })) }))}
    />
  );

  const pageTitle = LEAVES.find((item) => item.key === page)?.label;
  const header = (
    <Layout.Header className={`${styles.header} ${isMobile ? styles.mobileHeader : ""}`}>
      <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
        {isMobile && (
          <Button type="text" icon={<MenuOutlined />} onClick={() => setMenuOpen(true)}
            aria-label="打开菜单" className={styles.mobileMenuButton} />
        )}
        <div className={styles.pageMeta}>
          <Typography.Title level={1} className={styles.pageTitle}>{pageTitle}</Typography.Title>
          <span className={styles.pageDescription}>{DESCRIPTIONS[page]}</span>
        </div>
      </div>
      <div className={styles.headerActions}>
        <Badge count={pendingCount} size="small" offset={[-2, 2]}>
          <Button type="text" icon={<BellOutlined />} aria-label={`待审批 ${pendingCount} 项`}
            className={styles.iconButton} onClick={() => navigate("/agent/tasks?status=waiting_approval")} />
        </Badge>
        <Dropdown
          trigger={["click"]}
          menu={{
            items: [
              { key: "users", icon: <UserOutlined />, label: "账户管理" },
              { type: "divider" },
              { key: "logout", icon: <LogoutOutlined />, label: "退出登录", danger: true },
            ],
            onClick: ({ key }) => {
              if (key === "users") nav("users");
              if (key === "logout") { clearToken(); setLogged(false); }
            },
          }}
        >
          <Button className={styles.userButton} aria-label="管理员菜单">
            <Avatar size={28} icon={<UserOutlined />} style={{ background: "var(--console-accent)" }} />
            <span className={styles.userName}>管理员</span>
            <DownOutlined style={{ fontSize: 9 }} />
          </Button>
        </Dropdown>
      </div>
    </Layout.Header>
  );

  if (isMobile) {
    return (
      <Layout className={styles.layout}>
        {header}
        <Drawer
          placement="left"
          open={menuOpen}
          onClose={() => setMenuOpen(false)}
          width={280}
          styles={{ body: { padding: 12 } }}
        >
          <div className={styles.drawerBrand}>{brand}</div>
          {menuEl}
        </Drawer>
        <Layout.Content className={`${styles.content} ${styles.mobileContent} ${page.startsWith("agent/") ? styles.agentContent : ""}`}>
          <ConsoleRoutes />
        </Layout.Content>
      </Layout>
    );
  }

  return (
    <Layout className={styles.layout}>
      <Layout.Sider width={236} theme="light" className={styles.sider}>
        {brand}
        {menuEl}
        <div className={styles.siderFooter}>
          <strong>Small tips, big steps.</strong>
          <span>让内容整理更轻，让长期记忆更稳。</span>
        </div>
      </Layout.Sider>

      <Layout>
        {header}
        <Layout.Content className={`${styles.content} ${page.startsWith("agent/") ? styles.agentContent : ""}`}>
          <ConsoleRoutes />
        </Layout.Content>
      </Layout>
    </Layout>
  );
}
