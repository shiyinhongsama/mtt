import { App as CapacitorApp } from "@capacitor/app";
import { Capacitor } from "@capacitor/core";
import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";

const routeTargets: Record<string, string> = {
  "/library": "/today",
  "/add": "/today",
  "/me": "/today",
  "/review": "/today",
  "/insights": "/today",
  "/plans": "/today",
  "/onboarding": "/today",
  "/stats": "/me",
  "/pending": "/library",
};

/** Android 系统返回键先交给打开的弹层，再按学习路由后退；首页保持系统最小化行为。 */
export default function AndroidBackHandler() {
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    if (!Capacitor.isNativePlatform()) return;
    const listener = CapacitorApp.addListener("backButton", () => {
      const event = new CustomEvent("mtt:android-back", { cancelable: true });
      if (!window.dispatchEvent(event)) return;

      if (location.pathname === "/today" || location.pathname === "/login") {
        CapacitorApp.minimizeApp();
        return;
      }
      const target = routeTargets[location.pathname];
      if (target) navigate(target);
      else navigate(-1);
    });
    return () => {
      void listener.then((handle) => handle.remove());
    };
  }, [location.pathname, navigate]);

  return null;
}
