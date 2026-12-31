import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AssetTypePanel } from "./AssetTypePanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows a PMS and its manager, and saves another type", async () => {
  const sent: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === "PATCH") sent.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify({ asset_type: "pms", manager: "Sample Managers" }));
  }));
  const onChanged = vi.fn(async () => {});
  const onEnterValue = vi.fn();
  render(<AssetTypePanel instrumentId={7} onChanged={onChanged} onEnterValue={onEnterValue} />);
  expect(await screen.findByText("Sample Managers")).toBeTruthy();
  expect(screen.getByText(/What's inside isn't known until its statement is added/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Enter a new value" }));
  expect(onEnterValue).toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "Save asset type" })).toBeNull();
  fireEvent.change(screen.getByLabelText("Portfolio manager (optional)"), { target: { value: "Another Sample" } });
  fireEvent.click(screen.getByRole("button", { name: "Save asset type" }));
  await waitFor(() => expect(onChanged).toHaveBeenCalled());
  expect(sent).toEqual([{ asset_type: "pms", manager: "Another Sample" }]);
});

it("lets a deposit be only a deposit or a property", async () => {
  const sent: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === "PATCH") sent.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify({ asset_type: null, manager: null }));
  }));
  render(<AssetTypePanel instrumentId={7} deposit onChanged={async () => {}} onEnterValue={() => {}} />);
  fireEvent.click(await screen.findByRole("combobox", { name: "Asset type" }));
  expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual(["Fixed deposit", "Property"]);
  expect(screen.queryByRole("button", { name: "Enter a new value" })).toBeNull();
});
