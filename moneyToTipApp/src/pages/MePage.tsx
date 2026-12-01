import { useEffect, useState } from "react";
import { Capacitor } from "@capacitor/core";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, clearToken, getApiBase } from "../api/client";
import ServerAddressSheet from "../components/ServerAddressSheet";
import type { ApiTokenInfo, Plan, Stats } from "../api/types";
import Button from "../components/ui/Button";
import Sheet from "../components/ui/Sheet";
import { clearReviewSnapshot } from "../features/review/snapshot";

interface Me {
  id: number;
  username: string;
  role: string;
}

/** 我的：个人信息 + 今日概览 + 我的计划 + 我的令牌 + 退出登录 */
export default function MePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [me, setMe] = useState<Me | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [tokens, setTokens] = useState<ApiTokenInfo[]>([]);
  const [msg, setMsg] = useState("");
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [serverOpen, setServerOpen] = useState(false);

  useEffect(() => {
    api<Me>("/identity/me").then(setMe).catch(() => undefined);
    api<Stats>("/stats").then(setStats).catch(() => undefined);
    api<Plan[]>("/plans").then(setPlans).catch(() => undefined);
    loadTokens();
  }, []);

  const loadTokens = () => {
    api<ApiTokenInfo[]>("/identity/tokens").then(setTokens).catch(() => undefined);
  };

  const revoke = async (t: ApiTokenInfo) => {
    if (!window.confirm(`吊销令牌 ${t.masked}？该设备将立即退出。`)) return;
    try {
      await api(`/identity/tokens/${t.id}/revoke`, { method: "POST" });
      setMsg("已吊销");
      loadTokens();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "吊销失败");
    }
  };

  const logout = () => {
    clearToken();
    clearReviewSnapshot();
    setConfirmLogout(false);
    navigate("/login", { replace: true });
  };

  const serverChanged = () => {
    clearToken();
    clearReviewSnapshot();
    queryClient.clear();
    setServerOpen(false);
    navigate("/login", { replace: true });
  };

  const fmt = (v: string) => new Date(v).toLocaleString("zh-CN", { hour12: false });

  return (
    <div>
      <div className="view-title">我的</div>

      <div className="me-card">
        <div className="me-avatar">{me?.username?.slice(0, 1)?.toUpperCase() ?? "?"}</div>
        <div>
          <div className="me-name">{me?.username ?? "…"}</div>
          <div className="me-role">{me?.role === "admin" ? "管理员" : "普通用户"}</div>
        </div>
      </div>

      {stats && (
        <div className="me-stats">
          <div><b>{stats.reviewed_today}</b><span>今日已答</span></div>
          <div><b>{stats.due_today}</b><span>今日待复习</span></div>
          <div><b>{stats.mature_count}</b><span>已掌握</span></div>
          <div><b>{stats.active_questions}</b><span>在库题目</span></div>
        </div>
      )}

      <div className="me-section-title">我的计划</div>
      {plans.length === 0 ? (
        <a className="me-row" href="#/plans">
          <span>还没有学习计划</span>
          <span className="me-row-right">新建学习计划 →</span>
        </a>
      ) : (
        plans.map((p) => (
          <a className="me-row" href="#/plans" key={p.id}>
            <span>{p.name}</span>
            <span className="me-row-right">
              今日 {Math.min(p.today_done, p.daily_goal)}/{p.daily_goal}
              {p.goal_met && <em className="me-tag">已达成</em>}
            </span>
          </a>
        ))
      )}

      {Capacitor.isNativePlatform() && (
        <>
          <div className="me-section-title">连接</div>
          <button className="me-row me-server" onClick={() => setServerOpen(true)}>
            <span>服务器地址</span>
            <span className="me-row-right me-server-address">{getApiBase()}</span>
          </button>
        </>
      )}

      <div className="me-section-title">我的令牌</div>
      {tokens.filter((t) => !t.revoked).length === 0 ? (
        <div className="me-empty">没有可用令牌，请联系管理员签发</div>
      ) : (
        tokens.map((t) => (
          <div className="me-row" key={t.id}>
            <span className="me-mono">{t.masked}</span>
            <span className="me-row-right me-sub">
              {t.last_used_at ? `最近 ${fmt(t.last_used_at)}` : "未使用"}
              {!t.revoked && (
                <button className="me-revoke" onClick={() => revoke(t)}>吊销</button>
              )}
            </span>
          </div>
        ))
      )}
      <p className="me-hint">多端登录各用一个令牌；设备丢失或泄露时在这里吊销。令牌由管理员在管理端签发。</p>

      {msg && <div className="form-msg">{msg}</div>}

      <button className="btn ghost block" style={{ marginTop: 20 }} onClick={() => setConfirmLogout(true)}>
        退出登录
      </button>
      <p className="me-hint" style={{ textAlign: "center" }}>忙里偷题 · Small tips, big steps</p>

      {confirmLogout && <Sheet title="退出登录？" onClose={() => setConfirmLogout(false)}>
        <p>本机令牌和未完成的复习快照会被清除，服务器上的学习记录不受影响。</p>
        <Button block variant="danger" onClick={logout}>确认退出</Button>
        <Button block variant="ghost" onClick={() => setConfirmLogout(false)}>取消</Button>
      </Sheet>}
      {serverOpen && <ServerAddressSheet onClose={() => setServerOpen(false)} onSaved={serverChanged} />}
    </div>
  );
}
