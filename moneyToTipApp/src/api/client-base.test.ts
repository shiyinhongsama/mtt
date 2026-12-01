import { afterEach, expect, it, vi } from "vitest";
import { api, clearToken, getApiBase, normalizeApiBase, setApiBase, setToken } from "./client";

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

it("uses a normalized persisted server address for subsequent API requests", async () => {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ ok: true }));
  vi.stubGlobal("fetch", fetchMock);
  setToken("token");

  expect(setApiBase(" 192.168.1.20:9000/ ")).toBe("http://192.168.1.20:9000");
  await api("/stats");

  expect(fetchMock).toHaveBeenCalledWith("http://192.168.1.20:9000/api/v1/stats", expect.anything());
  expect(getApiBase()).toBe("http://192.168.1.20:9000");
});

it("keeps the device server setting when clearing login credentials", () => {
  setApiBase("https://example.com");
  setToken("token");
  clearToken();
  expect(getApiBase()).toBe("https://example.com");
  expect(localStorage.getItem("mtt_token")).toBeNull();
});

it.each([
  "ftp://example.com",
  "http://user:password@example.com",
  "http://example.com/api",
  "http://example.com?x=1",
])("rejects unsafe or ambiguous server addresses: %s", (value) => {
  expect(() => normalizeApiBase(value)).toThrow();
});

it("uses the build default again when the override is reset", () => {
  setApiBase("http://192.168.1.20:8000");
  setApiBase("");
  expect(localStorage.getItem("mtt_api_base")).toBeNull();
});
