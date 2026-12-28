import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../App", () => ({ App: () => <p>Upstream&apos;s app</p> }));
vi.mock("./adapted/App", () => ({ App: () => <p>Our app</p> }));

const reload = vi.hoisted(() => vi.fn());
vi.mock("./reload", () => ({ reload }));

// Their first load takes longer than a test may on a busy computer.
beforeAll(async () => {
  await Promise.all([import("./ui"), import("./OriginalApp"), import("./components/OriginalScreenLink")]);
}, 60_000);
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

  it("gives the app an address that changed just before it was there", async () => {
    const { App } = await import("./ui");
    await import("./adapted/App");
    await Promise.resolve();
    window.history.replaceState(null, "", "/#holdings");
    window.dispatchEvent(new HashChangeEvent("hashchange", { newURL: window.location.href }));
    // The app writes its own page there as it starts.
    window.history.replaceState(null, "", "/#overview");
    const followed = vi.fn(() => window.location.hash);
    window.addEventListener("hashchange", followed);
    render(<App />);
    expect(await screen.findByText("Our app")).toBeTruthy();
    expect(followed).toHaveBeenCalledTimes(1);
    expect(followed).toHaveReturnedWith("#holdings");
    window.removeEventListener("hashchange", followed);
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
