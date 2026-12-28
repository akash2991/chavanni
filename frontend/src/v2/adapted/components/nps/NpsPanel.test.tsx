import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import NpsPanel from "./NpsPanel";

const mockApiJson = vi.fn();
vi.mock("../../../../lib/api", async () => ({
  ...(await vi.importActual<typeof import("../../../../lib/api")>("../../../../lib/api")),
  apiJson: (...args: unknown[]) => mockApiJson(...args),
}));

afterEach(() => mockApiJson.mockReset());

const summary = {
  accounts: [],
  holdings: [],
  events: [],
  tax_note: "NPS tax isn't supported yet",
  nav_feed_enabled: true,
};

describe("NpsPanel", () => {
  it("says that NPS couldn't be loaded instead of showing 0 schemes or the download as off", async () => {
    let working = false;
    mockApiJson.mockImplementation(async (url: string) => {
      if (!url.startsWith("/api/nps/summary")) return { pans: [] };
      if (!working) throw new Error("Server trouble");
      return summary;
    });
    render(<NpsPanel part="entry" privacy={false} />);
    expect((await screen.findByRole("alert")).textContent).toContain("Server trouble");
    expect(screen.queryByText(/0 schemes/)).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();

    working = true;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText(/0 schemes/);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows figures on Holdings only when there is NPS, and never a way to add there", async () => {
    let accounts: object[] = [];
    mockApiJson.mockImplementation(async (url: string) =>
      url.startsWith("/api/nps/summary") ? { ...summary, accounts } : { pans: [] }
    );
    const { container, unmount } = render(<NpsPanel part="figures" privacy={false} />);
    await waitFor(() => expect(mockApiJson).toHaveBeenCalledTimes(2));
    expect(container.textContent).toBe("");
    unmount();
    accounts = [{ id: 1, label: "Sample NPS", owner_pan: "ABCDE1234F", tier: "I", locked: true }];
    render(<NpsPanel part="figures" privacy={false} />);
    expect(await screen.findByText(/Tier I is locked/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
  });
});
