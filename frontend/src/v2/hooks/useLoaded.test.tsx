import { cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiJson } from "../../lib/api";
import { useLoaded } from "./useLoaded";

const answer = (value: number) => new Response(JSON.stringify({ value }));
const open = (url: string, token: unknown) => renderHook(() => useLoaded<{ value: number }>(url, token));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("useLoaded", () => {
  it("shows the last answer at once when a page is opened again, and still asks again", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(answer(1)).mockResolvedValueOnce(answer(2));
    vi.stubGlobal("fetch", fetchMock);
    const token = {};
    const first = open("/api/x", token);
    expect(first.result.current.data).toBeNull();
    await waitFor(() => expect(first.result.current.data).toEqual({ value: 1 }));
    first.unmount();

    const second = open("/api/x", token);
    expect(second.result.current.data).toEqual({ value: 1 });
    await waitFor(() => expect(second.result.current.data).toEqual({ value: 2 }));
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("shows no earlier answer for other data, another address or a plain token", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => answer(1)));
    const token = {};
    for (const kept of [token, 7]) {
      const first = open("/api/x", kept);
      await waitFor(() => expect(first.result.current.data).toEqual({ value: 1 }));
      first.unmount();
    }
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => undefined)));
    expect(open("/api/x", {}).result.current.data).toBeNull();
    expect(open("/api/x?pan_id=p2", token).result.current.data).toBeNull();
    expect(open("/api/x", 7).result.current.data).toBeNull();
  });

  it("forgets every answer when something is saved, even one asked for before", async () => {
    const token = {};
    let finish: (res: Response) => void = () => undefined;
    const fetchMock = vi.fn((_url: string, init?: RequestInit) =>
      init?.method === "POST" ? Promise.resolve(answer(0)) : new Promise<Response>((done) => (finish = done))
    );
    vi.stubGlobal("fetch", fetchMock);
    const first = open("/api/x", token);
    await apiJson("/api/save", { method: "POST" });
    finish(answer(1));
    await waitFor(() => expect(first.result.current.data).toEqual({ value: 1 }));
    first.unmount();
    expect(open("/api/x", token).result.current.data).toBeNull();
  });

  it("shows no earlier answer after a failed refresh", async () => {
    const token = {};
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(answer(1)).mockRejectedValue(new TypeError("offline")));
    const first = open("/api/x", token);
    await waitFor(() => expect(first.result.current.data).toEqual({ value: 1 }));
    first.unmount();
    const second = open("/api/x", token);
    await waitFor(() => expect(second.result.current.failed).toMatch(/can't be reached/));
    expect(second.result.current.data).toBeNull();
  });
});
