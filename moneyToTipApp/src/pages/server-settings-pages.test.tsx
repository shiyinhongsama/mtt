import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { getApiBase, setToken } from "../api/client";
import { renderAt } from "../test/render";
import LoginPage from "./LoginPage";
import MePage from "./MePage";

vi.mock("@capacitor/core", () => ({ Capacitor: { isNativePlatform: () => true } }));

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

it("allows setting the server before logging in on Android", async () => {
  const user = userEvent.setup();
  renderAt("/login", <LoginPage />);

  await user.click(screen.getByRole("button", { name: "设置服务器地址" }));
  await user.type(screen.getByLabelText("HTTP / HTTPS 地址"), "192.168.1.30:8000");
  await user.click(screen.getByRole("button", { name: "保存并使用" }));

  expect(screen.queryByRole("dialog", { name: "服务器地址" })).not.toBeInTheDocument();
  expect(getApiBase()).toBe("http://192.168.1.30:8000");
});

it("clears old-server credentials and snapshots after changing the server", async () => {
  const user = userEvent.setup();
  setToken("old-server-token");
  localStorage.setItem("mtt_review_snapshot_v2", "old-server-snapshot");
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url === "/api/v1/identity/me") return Response.json({ id: 2, username: "learner", role: "user" });
    if (url === "/api/v1/stats") return Response.json({ reviewed_today: 0, due_today: 0, mature_count: 0, active_questions: 0 });
    if (url === "/api/v1/plans") return Response.json([]);
    if (url === "/api/v1/identity/tokens") return Response.json([]);
    throw new Error(`Unexpected request: ${url}`);
  }));
  renderAt("/me", <Routes>
    <Route path="/me" element={<MePage />} />
    <Route path="/login" element={<div>新服务器登录页</div>} />
  </Routes>);

  await user.click(await screen.findByRole("button", { name: /服务器地址/ }));
  await user.type(screen.getByLabelText("HTTP / HTTPS 地址"), "https://example.com");
  await user.click(screen.getByRole("button", { name: "保存并使用" }));

  expect(await screen.findByText("新服务器登录页")).toBeVisible();
  expect(getApiBase()).toBe("https://example.com");
  expect(localStorage.getItem("mtt_token")).toBeNull();
  expect(localStorage.getItem("mtt_review_snapshot_v2")).toBeNull();
});
