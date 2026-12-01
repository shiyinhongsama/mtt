import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { getApiBase } from "../api/client";
import ServerAddressSheet from "./ServerAddressSheet";

afterEach(() => localStorage.clear());

it("normalizes and saves a device server address", async () => {
  const user = userEvent.setup();
  const saved = vi.fn();
  render(<ServerAddressSheet onClose={vi.fn()} onSaved={saved} />);

  await user.type(screen.getByLabelText("HTTP / HTTPS 地址"), "192.168.1.20:9000/");
  await user.click(screen.getByRole("button", { name: "保存并使用" }));

  expect(getApiBase()).toBe("http://192.168.1.20:9000");
  expect(saved).toHaveBeenCalledWith("http://192.168.1.20:9000");
});

it("shows validation errors without saving", async () => {
  const user = userEvent.setup();
  const saved = vi.fn();
  render(<ServerAddressSheet onClose={vi.fn()} onSaved={saved} />);

  await user.type(screen.getByLabelText("HTTP / HTTPS 地址"), "http://example.com/api");
  await user.click(screen.getByRole("button", { name: "保存并使用" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("不要附加路径");
  expect(saved).not.toHaveBeenCalled();
});
