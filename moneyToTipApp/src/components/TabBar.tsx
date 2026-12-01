import { NavLink } from "react-router-dom";
import Icon from "./ui/Icon";

const tabs = [
  { to: "/today", label: "今日", icon: "today" },
  { to: "/library", label: "题库", icon: "library" },
  { to: "/add", label: "导入", icon: "add" },
  { to: "/me", label: "我的", icon: "me" },
] as const;

export default function TabBar() {
  return (
    <nav id="tabbar" aria-label="主导航">
      {tabs.map((tab) => (
        <NavLink key={tab.to} to={tab.to} className={({ isActive }) => (isActive ? "active" : "")}>
          <Icon name={tab.icon} className="tab-icon" />
          <span>{tab.label}</span>
        </NavLink>
      ))}
    </nav>
  );
}
