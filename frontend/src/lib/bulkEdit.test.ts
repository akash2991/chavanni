import { describe, expect, it } from "vitest";
import type { components } from "../api/schema";
import {
  buildBulkEditChanges,
  computeBulkEditEligibility,
  hasIncompleteSetField,
  initialBulkEditDraft,
  partitionBulkEditRows,
} from "./bulkEdit";

type RecentEventDto = components["schemas"]["RecentEventDto"];

function makeRow(overrides: Partial<RecentEventDto> & { id: number }): RecentEventDto {
  return {
    trade_date: "2026-04-10",
    event_type: "BUY",
    instrument_id: 1,
    instrument_name: "Alpha Ltd",
    instrument_kind: "equity",
    account_id: 10,
    account_label: "Demat",
    owner_pan: "ABCDE1234F",
    quantity: "10.0000",
    price: "100.00",
    amount: "1000.00",
    fees: "10.00",
    currency: "INR",
    source_kind: "manual",
    cost_known: true,
    quality: null,
    ...overrides,
  } as unknown as RecentEventDto;
}

describe("bulkEdit helpers", () => {
  it("partitions FD snapshots and NPS scheme changes into locked rows", () => {
    const fd = makeRow({ id: 1, instrument_kind: "fixed_deposit", event_type: "VALUATION" });
    const nps = makeRow({ id: 2, instrument_kind: "nps", nps_scheme_change: true });
    const buy = makeRow({ id: 3 });

    const part = partitionBulkEditRows([fd, nps, buy]);
    expect(part.editable.map((r) => r.id)).toEqual([3]);
    expect(part.locked.map((l) => l.event.id)).toEqual([1, 2]);
    expect(part.locked[0].reason).toMatch(/FD snapshot/);
    expect(part.locked[1].reason).toMatch(/Scheme change/);
  });

  it("disables uniform fees across mixed currencies", () => {
    const inrBuy = makeRow({ id: 1, currency: "INR" });
    const usdBuy = makeRow({ id: 2, currency: "USD" });

    const elig = computeBulkEditEligibility([inrBuy, usdBuy], [inrBuy, usdBuy]);
    expect(elig.fees.show).toBe(false);
    expect(elig.fees.disabledReason).toMatch(/one currency/);
  });

  it("exposes acquired_on on SEGREGATION and marks cost_known unknown-only", () => {
    const seg = makeRow({ id: 1, event_type: "SEGREGATION", cost_known: true });
    const open = makeRow({ id: 2, event_type: "OPENING_LOT", cost_known: false });

    const elig = computeBulkEditEligibility([seg, open], [seg, open]);
    expect(elig.acquiredOn.show).toBe(true);
    expect(elig.costKnown.show).toBe(true);
    expect(elig.costKnown.note).toMatch(/actual cost individually/);

    const draft = {
      ...initialBulkEditDraft(),
      costKnownMode: "unknown" as const,
      acquiredOnMode: "clear" as const,
    };
    expect(buildBulkEditChanges(draft, elig)).toEqual({
      cost_known: false,
      acquired_on: "",
    });
  });

  it("exposes dividend_tax_country only for foreign dividends and drops ineligible fields on event_type change", () => {
    const div1 = makeRow({ id: 1, event_type: "DIVIDEND", currency: "USD" });
    const div2 = makeRow({ id: 2, event_type: "DIVIDEND", currency: "USD" });

    const eligDiv = computeBulkEditEligibility([div1, div2], [div1, div2]);
    expect(eligDiv.dividendTaxCountry.show).toBe(true);

    const eligChanged = computeBulkEditEligibility([div1, div2], [div1, div2], "BUY");
    expect(eligChanged.dividendTaxCountry.show).toBe(false);

    const draft = {
      ...initialBulkEditDraft(),
      eventTypeMode: "set" as const,
      eventType: "BUY",
      dividendTaxCountryMode: "set" as const,
      dividendTaxCountry: "US",
    };
    expect(buildBulkEditChanges(draft, eligChanged)).toEqual({ event_type: "BUY" });
  });

  it("offers matching un-withheld RSU vest options for SELL rows in one instrument and owner", () => {
    const vestOk = makeRow({
      id: 1,
      event_type: "RSU_VEST",
      trade_date: "2025-05-01",
      rsu_vest_key: "vest-ok",
      withheld_shares: "0",
      grant_number: "G-1",
    });
    const vestWithheld = makeRow({
      id: 2,
      event_type: "RSU_VEST",
      trade_date: "2025-05-02",
      rsu_vest_key: "vest-w",
      withheld_shares: "4",
    });
    const sell = makeRow({ id: 3, event_type: "SELL", linked_vest_key: null });

    const elig = computeBulkEditEligibility([sell], [vestOk, vestWithheld, sell]);
    expect(elig.linkedVestKey.show).toBe(true);
    expect(elig.linkedVestKey.options.map((o) => o.value)).toEqual(["vest-ok"]);
    expect(elig.grantNumber.show).toBe(true);
  });

  it("never emits clear sentinels when set-value inputs are blank", () => {
    const div = makeRow({ id: 1, event_type: "DIVIDEND", currency: "USD" });
    const eligDiv = computeBulkEditEligibility([div], [div]);
    const blankDivDraft = {
      ...initialBulkEditDraft(),
      dividendTaxCountryMode: "set" as const,
      dividendTaxCountry: "   ",
    };
    expect(buildBulkEditChanges(blankDivDraft, eligDiv)).toEqual({});
    expect(hasIncompleteSetField(blankDivDraft, eligDiv)).toBe(true);

    const open = makeRow({ id: 2, event_type: "OPENING_LOT" });
    const eligOpen = computeBulkEditEligibility([open], [open]);
    const blankOpenDraft = {
      ...initialBulkEditDraft(),
      acquiredOnMode: "set" as const,
      acquiredOn: "",
    };
    expect(buildBulkEditChanges(blankOpenDraft, eligOpen)).toEqual({});
    expect(hasIncompleteSetField(blankOpenDraft, eligOpen)).toBe(true);

    const sell = makeRow({ id: 3, event_type: "SELL" });
    const eligSell = computeBulkEditEligibility([sell], [sell]);
    const blankGrantDraft = {
      ...initialBulkEditDraft(),
      grantNumberMode: "set" as const,
      grantNumber: "",
    };
    expect(buildBulkEditChanges(blankGrantDraft, eligSell)).toEqual({});
    expect(hasIncompleteSetField(blankGrantDraft, eligSell)).toBe(true);
  });
});
