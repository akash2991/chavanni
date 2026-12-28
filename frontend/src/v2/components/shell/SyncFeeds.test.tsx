import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SyncButton, SyncStatus, type SyncState } from "./SyncFeeds";

const show = (over: Partial<SyncState>) => {
  const sync: SyncState = {
    syncing: false, failed: false, checkedAt: undefined, sampleMode: false, onSync: vi.fn(), onShowFeeds: vi.fn(), ...over,
  };
  const { container } = render(
    <>
      <SyncButton sync={sync} showName={false} />
      <p>
        <SyncStatus sync={sync} />
      </p>
    </>
  );
  return { sync, status: container.querySelector("p")!.textContent };
};
const button = () => screen.getByRole<HTMLButtonElement>("button", { name: "Sync feeds" });

afterEach(cleanup);

describe("Sync feeds in the sidebar", () => {
  it("syncs, and says when it last did or that it never has", () => {
    const { sync, status } = show({ checkedAt: "2020-01-02T03:00:00+00:00" });
    expect(status).toBe("Synced 2 Jan 2020 08:30");
    expect(button().title).toBe("Sync feeds. Synced 2 Jan 2020 08:30");
    fireEvent.click(button());
    expect(sync.onSync).toHaveBeenCalledOnce();
    cleanup();
    expect(show({ checkedAt: null }).status).toBe("Not synced yet");
  });

  it("doesn't start twice, nor with sample data", () => {
    const { sync, status } = show({ syncing: true });
    expect(status).toBe("Syncing prices and rates…");
    expect(button().getAttribute("aria-busy")).toBe("true");
    fireEvent.click(button());
    expect(sync.onSync).not.toHaveBeenCalled();
    cleanup();
    expect(show({ sampleMode: true }).status).toBe("Not available with sample data");
    expect(button().disabled).toBe(true);
  });

  it("leads to the feeds after a failure", () => {
    const { sync } = show({ failed: true });
    fireEvent.click(screen.getByRole("button", { name: "Some feeds failed: see which" }));
    expect(sync.onShowFeeds).toHaveBeenCalledOnce();
  });
});
