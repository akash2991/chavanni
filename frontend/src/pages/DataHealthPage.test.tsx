import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../api/schema";
import { DataHealthPage } from "./DataHealthPage";

type DataHealthResponse = components["schemas"]["DataHealthResponse"];
type DataHealthItemDto = components["schemas"]["DataHealthItemDto"];

/** `count` items that share one reason, as Quality groups them. */
function dataWith(code: string, label: string, count: number): DataHealthResponse {
  const items: DataHealthItemDto[] = Array.from({ length: count }, (_, i) => ({
    key: `${code}:${i + 1}`,
    category: "tax",
    code,
    label,
    state: "unknown",
    subject: `Share ${i + 1}`,
    subject_kind: "instrument",
    instrument_id: i + 1,
    count: 1,
    value: null,
    value_unknown: true,
    explanation: `${label}.`,
    detail: null,
    link_path: null,
    link_label: null,
  }));
  return {
    as_of: "2026-12-27",
    scope: "Family",
    pan_id: null,
    bucket: "all",
    empty: false,
    summary: {
      holdings_count: count,
      priced_holdings_count: 0,
      complete_holdings_count: 0,
      unpriced_count: count,
      rate_missing_count: 0,
      priced_value: null,
      complete_value: null,
      complete_pct: null,
      attention_count: count,
      all_clear: false,
      checked: { holdings: count, reconcile_rows: 0, sources: 0, feeds: 0, backup: false },
    },
    items,
    sources: [],
    feeds: [],
    backup: {
      last_good_date: null,
      file: null,
      kind: null,
      size_bytes: null,
      modified_at: null,
      limit_days: 7,
      age_days: null,
      stale: false,
      status: "missing",
      last_run_status: null,
      last_run_at: null,
      last_error: null,
    },
  };
}

describe("DataHealthPage", () => {
  it("renders token_expiring_soon warnings even when the ledger is empty", () => {
    const emptyWithTokenWarning: DataHealthResponse = {
      as_of: ["2026", "12", "23"].join("-"),
      scope: "Family",
      pan_id: null,
      bucket: "all",
      empty: true,
      summary: {
        holdings_count: 0,
        priced_holdings_count: 0,
        complete_holdings_count: 0,
        unpriced_count: 0,
        rate_missing_count: 0,
        priced_value: null,
        complete_value: null,
        complete_pct: null,
        attention_count: 1,
        all_clear: false,
        checked: {
          holdings: 0,
          reconcile_rows: 0,
          sources: 0,
          feeds: 0,
          backup: false,
        },
      },
      items: [
        {
          key: "token_expiring_soon:1",
          category: "token",
          code: "token_expiring_soon",
          label: "Connected app token expiring soon",
          state: "incomplete",
          subject: "Email CAS",
          subject_kind: "token",
          count: 1,
          value: null,
          value_unknown: true,
          explanation: "Token 'Email CAS' is in use and expires in 10 days.",
          detail: "Expires 2027-01-02 IST (10d left)",
          link_path: "/settings?tab=mcp",
          link_label: "Open Connected apps & AI",
        },
      ],
      sources: [],
      feeds: [],
      backup: {
        last_good_date: null,
        file: null,
        kind: null,
        size_bytes: null,
        modified_at: null,
        limit_days: 7,
        age_days: null,
        stale: false,
        status: "missing",
        last_run_status: null,
        last_run_at: null,
        last_error: null,
      },
    };

    render(
      <DataHealthPage
        data={emptyWithTokenWarning}
        privacy={false}
        accounts={[]}
        onNavigate={vi.fn()}
      />
    );

    expect(screen.getByText("Nothing to check yet")).toBeTruthy();
    expect(screen.getByText("Connected app token expiring soon")).toBeTruthy();
    expect(screen.getByText("Email CAS")).toBeTruthy();
  });

  it("lists every instrument question with no toggle, and a bulk answer covers the last one", () => {
    render(
      <DataHealthPage
        data={dataWith("listing_not_known", "Listing not known", 7)}
        privacy={false}
        accounts={[]}
        onNavigate={vi.fn()}
      />
    );

    for (let i = 1; i <= 7; i++) {
      expect(screen.getByRole("group", { name: `Is Share ${i} listed in India?` })).toBeTruthy();
    }
    expect(screen.queryByRole("button", { name: /show \d+ more/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "All listed in India" }));
    const last = screen.getByRole("group", { name: "Is Share 7 listed in India?" });
    expect(
      within(last).getByRole("button", { name: "Listed in India" }).getAttribute("aria-pressed")
    ).toBe("true");
    expect(screen.getByRole("button", { name: "Save 7 answers" })).toBeTruthy();
  });

  it("expands and collapses a long group that isn't a question", () => {
    render(
      <DataHealthPage
        data={dataWith("price_missing", "Price missing", 7)}
        privacy={false}
        accounts={[]}
        onNavigate={vi.fn()}
      />
    );

    expect(screen.queryByText("Share 7")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /show 4 more/i }));
    expect(screen.getByText("Share 7")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(screen.queryByText("Share 7")).toBeNull();
  });

  it("compacts the completeness summary while keeping issue rows exact", () => {
    const base = dataWith("cost_unknown", "Cost unknown", 1);
    const populated: DataHealthResponse = {
      ...base,
      summary: {
        ...base.summary,
        holdings_count: 28,
        priced_holdings_count: 28,
        complete_holdings_count: 25,
        unpriced_count: 0,
        priced_value: "45490085.20",
        complete_value: "41525815.00",
        complete_pct: "91.3",
      },
      items: [
        {
          ...base.items![0]!,
          category: "cost",
          state: "incomplete",
          value: "3964270.20",
          value_unknown: false,
        },
      ],
    };

    render(
      <DataHealthPage
        data={populated}
        privacy={false}
        accounts={[]}
        onNavigate={vi.fn()}
      />
    );

    expect(screen.getByText("₹4.15 Cr").getAttribute("title")).toBe("₹4,15,25,815");
    expect(screen.getByText("₹4.55 Cr").getAttribute("title")).toBe("₹4,54,90,085");
    expect(screen.getByText("₹39,64,270.20").getAttribute("title")).toBeNull();
  });

  it("marks a switched-off feed Off, not Fresh, and still warns about missing or old data", () => {
    const feed = {
      data_date: null,
      age_days: null,
      limit_days: 4,
      last_run_at: null,
      last_run_status: null,
      last_error: null,
      last_success_at: null,
    };
    const recent = { data_date: "2026-12-26", age_days: 1 };
    const old = { data_date: "2026-12-01", age_days: 26 };
    render(
      <DataHealthPage
        data={{
          ...dataWith("cost_unknown", "Cost unknown", 1),
          feeds: [
            { ...feed, job_name: "a", label: "Off, never run", enabled: false, stale: false },
            { ...feed, ...recent, job_name: "b", label: "Off, recent", enabled: false, stale: false },
            { ...feed, ...old, job_name: "c", label: "Off, old", enabled: false, stale: true },
            { ...feed, ...recent, job_name: "d", label: "On, recent", enabled: true, stale: false },
            { ...feed, job_name: "e", label: "On, never run", enabled: true, stale: true },
          ],
        }}
        privacy={false}
        accounts={[]}
        onNavigate={vi.fn()}
      />
    );

    const status = (label: string) => screen.getByText(label).nextElementSibling?.textContent;
    expect(status("Off, never run")).toBe("Off");
    expect(status("Off, recent")).toBe("Off");
    expect(status("Off, old")).toBe("Old");
    expect(status("On, recent")).toBe("Fresh");
    expect(status("On, never run")).toBe("No data");
  });

  it("displays the member label alongside the six-bullet masked PAN scope", () => {
    const scoped: DataHealthResponse = {
      ...dataWith("cost_unknown", "Cost unknown", 1),
      scope: "Aarav (Primary) · ••••••234F",
      pan_id: "p123456789012",
    };

    render(
      <DataHealthPage
        data={scoped}
        privacy={false}
        accounts={[]}
        onNavigate={vi.fn()}
      />
    );

    expect(screen.getByText("Aarav (Primary) · ••••••234F")).toBeTruthy();
  });
});
