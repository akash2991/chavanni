import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../App", () => ({ App: () => <p>Upstream&apos;s app</p> }));
vi.mock("./adapted/App", () => ({ App: () => <p>Our app</p> }));

const reload = vi.hoisted(() => vi.fn());
vi.mock("./reload", () => ({ reload }));

beforeEach(() => {
  vi.resetModules();
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  reload.mockClear();
  vi.unstubAllGlobals();
});

describe("which screens open", () => {
  it("opens ours until the original ones are chosen, and leads back", async () => {
    let { App } = await import("./ui");
    const { unmount } = render(<App />);
    expect(await screen.findByText("Our app")).toBeTruthy();
    expect(screen.queryByText("Upstream's app")).toBeNull();
    const { OriginalScreenLink } = await import("./components/OriginalScreenLink");
    render(<OriginalScreenLink />);
    fireEvent.click(screen.getByRole("button", { name: "Show original screen" }));
    expect(reload).toHaveBeenCalledTimes(1);
    unmount();
    cleanup();

    vi.resetModules();
    ({ App } = await import("./ui"));
    render(<App />);
    expect(await screen.findByText("Upstream's app")).toBeTruthy();
    expect(screen.queryByText("Our app")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show new screens" }));
    const { showsOriginalScreens } = await import("./choice");
    expect(showsOriginalScreens()).toBe(false);
    expect(reload).toHaveBeenCalledTimes(2);
  });

  it("doesn't reload when the browser can't keep the choice", async () => {
    const { showOriginalScreens } = await import("./choice");
    vi.stubGlobal("localStorage", {
      getItem: () => null,
      setItem: () => {
        throw new Error("blocked");
      },
      clear: () => undefined,
    });
    showOriginalScreens();
    expect(reload).not.toHaveBeenCalled();
  });
});
