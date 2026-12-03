import {
  AppstoreOutlined,
  BellOutlined,
  DashboardOutlined,
  ImportOutlined,
  DatabaseOutlined,
  FolderOutlined,
  MenuOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  TeamOutlined,
} from "@ant-design/icons";
import { Badge, Button, Drawer, Grid, Layout, Menu, Typography } from "antd";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { clearToken, getToken } from "./api";
import { agentApi } from "./agent/api";
import LoginPage from "./pages/LoginPage";
import ConsoleRoutes from "./routes";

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

export default function App() {
  const [logged, setLogged] = useState(Boolean(getToken()));
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const page = LEAVES.find((item) => location.pathname.startsWith(`/${item.key}`))?.key ?? "dashboard";
  const [pendingCount, setPendingCount] = useState(0);

  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md; // <768px：抽屉菜单 + 堆叠布局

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

  const menuEl = (
    <Menu
      mode={isMobile ? "vertical" : "inline"}
      selectedKeys={[page]}
      onClick={(event) => nav(event.key)}
      style={{ background: "transparent", borderInlineEnd: "none" }}
      items={MENU.map((item) => ({ key: item.key, icon: item.icon, label: item.label,
        children: item.children?.map((child) => ({ key: child.key, label: child.label })) }))}
    />
  );

  const pageTitle = LEAVES.find((item) => item.key === page)?.label;
  const header = (
    <Layout.Header style={{
      background: "#FBF9F4", borderBottom: "1px solid #CFC9BA",
      display: "flex", alignItems: "center", justifyContent: "space-between",
      padding: isMobile ? "0 16px" : "0 28px", height: 56, lineHeight: "56px",
      position: "sticky", top: 0, zIndex: 10,
    }}>
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        {isMobile && (
          <Button type="text" icon={<MenuOutlined />} onClick={() => setMenuOpen(true)}
            aria-label="打开菜单" />
        )}
        <Typography.Title level={5} style={{ margin: 0, fontFamily: "'Noto Serif SC',serif" }}>
          {pageTitle}
        </Typography.Title>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <Badge count={pendingCount} size="small" offset={[-2, 2]}>
          <Button type="text" icon={<BellOutlined />} aria-label={`待审批 ${pendingCount} 项`}
            onClick={() => navigate("/agent/tasks?status=waiting_approval")} />
        </Badge>
        <Button onClick={() => { clearToken(); setLogged(false); }}>退出登录</Button>
      </div>
    </Layout.Header>
  );

  if (isMobile) {
    return (
      <Layout style={{ minHeight: "100vh" }}>
        {header}
        <Drawer
          placement="left"
          open={menuOpen}
          onClose={() => setMenuOpen(false)}
          width={230}
          styles={{ body: { padding: 0, background: "#F4F1EA" } }}
        >
          <div style={{ padding: "20px 20px 12px" }}>
            <Typography.Title level={4} style={{ fontFamily: "'Noto Serif SC',serif", margin: 0 }}>
              忙里偷题
            </Typography.Title>
            <Typography.Text type="secondary" style={{ fontSize: 11, letterSpacing: 3 }}>
              管理端 · CONSOLE
            </Typography.Text>
          </div>
          {menuEl}
        </Drawer>
        <Layout.Content style={{ padding: 16 }}>
          <ConsoleRoutes />
        </Layout.Content>
      </Layout>
    );
  }

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Sider width={216} theme="light"
        style={{ borderRight: "1px solid #CFC9BA", background: "#F4F1EA" }}>
        <div style={{ padding: "22px 20px 18px" }}>
          <Typography.Title level={4} style={{ fontFamily: "'Noto Serif SC',serif", margin: 0 }}>
            忙里偷题
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 11, letterSpacing: 3 }}>
            MONEY TO TIP · 管理端
          </Typography.Text>
        </div>
        {menuEl}
        <div style={{ position: "absolute", bottom: 18, left: 20, fontSize: 11, color: "#777268" }}>
          Small tips, big steps.
        </div>
      </Layout.Sider>

      <Layout>
        {header}
        <Layout.Content style={{ padding: 28, maxWidth: 1080, width: "100%", margin: "0 auto" }}>
          <ConsoleRoutes />
        </Layout.Content>
      </Layout>
    </Layout>
  );
}
