import { ConfigProvider, App as AntdApp } from "antd";
import zhCN from "antd/locale/zh_CN";
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router-dom";
import App from "./App";
import "./global.css";

// 与移动学习端共享靛紫主色；Console 使用更紧凑的信息密度与中性画布。
createRoot(document.getElementById("root")!).render(
  <ConfigProvider
    locale={zhCN}
    theme={{
      token: {
        colorPrimary: "#6256D9",
        colorInfo: "#6256D9",
        colorSuccess: "#16836B",
        colorError: "#C94B5B",
        colorWarning: "#A66B18",
        colorBgLayout: "#F5F6FA",
        colorBgContainer: "#FFFFFF",
        colorText: "#202435",
        colorTextSecondary: "#73798B",
        colorBorder: "#E3E6EE",
        colorBorderSecondary: "#E8EAF1",
        borderRadius: 12,
        borderRadiusLG: 18,
        controlHeight: 40,
        fontFamily: `Inter, "SF Pro Text", "PingFang SC", "Microsoft YaHei", system-ui, -apple-system, sans-serif`,
        boxShadowSecondary: "0 12px 36px rgba(32,36,53,.10)",
      },
      components: {
        Menu: {
          itemBorderRadius: 12,
          itemSelectedBg: "#EFEDFF",
          itemSelectedColor: "#5045BD",
          itemHoverBg: "#F5F4FC",
          subMenuItemBg: "#FFFFFF",
        },
        Button: { borderRadius: 12, primaryShadow: "0 6px 16px rgba(98,86,217,.18)" },
        Card: { borderRadiusLG: 18 },
        Table: { headerBg: "#F8F9FC", rowHoverBg: "#F8F7FF" },
        Input: { activeShadow: "0 0 0 3px rgba(98,86,217,.10)" },
      },
    }}
  >
    <AntdApp>
      <HashRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </HashRouter>
    </AntdApp>
  </ConfigProvider>,
);
