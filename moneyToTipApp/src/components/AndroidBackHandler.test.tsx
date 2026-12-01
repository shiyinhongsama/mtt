import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import AndroidBackHandler from "./AndroidBackHandler";

const mocks = vi.hoisted(() => ({
  addListener: vi.fn(),
  minimizeApp: vi.fn(),
  isNativePlatform: vi.fn(),
}));

vi.mock("@capacitor/app", () => ({ App: { addListener: mocks.addListener, minimizeApp: mocks.minimizeApp } }));
vi.mock("@capacitor/core", () => ({ Capacitor: { isNativePlatform: mocks.isNativePlatform } }));

let backButton: () => void;

function renderAt(route: string) {
  render(
    <MemoryRouter initialEntries={[route]}>
      <AndroidBackHandler />
      <Routes>
        <Route path="/today" element={<p>今日页面</p>} />
        <Route path="/library" element={<p>题库页面</p>} />
        <Route path="/review" element={<p>复习页面</p>} />
        <Route path="/me" element={<p>我的页面</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.isNativePlatform.mockReturnValue(true);
  mocks.addListener.mockImplementation((_event, callback) => {
    backButton = callback;
    return Promise.resolve({ remove: vi.fn() });
  });
});

it("does not register a native listener in the browser", () => {
  mocks.isNativePlatform.mockReturnValue(false);
  renderAt("/library");
  expect(mocks.addListener).not.toHaveBeenCalled();
});

it.each(["/library", "/review", "/me"])("returns from %s to today", async (route) => {
  renderAt(route);
  await act(async () => backButton());
  expect(screen.getByText("今日页面")).toBeVisible();
  expect(mocks.minimizeApp).not.toHaveBeenCalled();
});

it("keeps the default minimize action only on the today page", async () => {
  renderAt("/today");
  await act(async () => backButton());
  expect(screen.getByText("今日页面")).toBeVisible();
  expect(mocks.minimizeApp).toHaveBeenCalledOnce();
});

it("lets an open dialog consume the back action", async () => {
  window.addEventListener("mtt:android-back", (event) => event.preventDefault(), { once: true });
  renderAt("/library");
  await act(async () => backButton());
  expect(screen.getByText("题库页面")).toBeVisible();
  expect(mocks.minimizeApp).not.toHaveBeenCalled();
});
