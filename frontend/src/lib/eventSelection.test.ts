import { describe, expect, it } from "vitest";
import {
  bulkDeleteSuccessMessage,
  linkedCoverIdsForSelection,
  selectionDeleteExpansion,
  singleDeleteConfirmPrompt,
  singleDeleteSuccessMessage,
  type EventSelectionItem,
} from "./eventSelection";

function makeEv(overrides: Partial<EventSelectionItem> & { id: number }): EventSelectionItem {
  return {
    event_type: "BUY",
    instrument_id: 1,
    owner_pan: "ABCDE1234F",
    nps_scheme_change: false,
    rsu_vest_key: null,
    linked_vest_key: null,
    ...overrides,
  };
}

describe("eventSelection helpers", () => {
  it("detects NPS scheme changes and RSU linked cover sales", () => {
    const vest = makeEv({ id: 1, event_type: "RSU_VEST", rsu_vest_key: "v1" });
    const cover = makeEv({ id: 2, event_type: "SELL", linked_vest_key: "v1" });
    const otherOwnerCover = makeEv({
      id: 3,
      event_type: "SELL",
      owner_pan: "FGHIJ5678K",
      linked_vest_key: "v1",
    });
    const nps = makeEv({ id: 4, nps_scheme_change: true });
    const events = [vest, cover, otherOwnerCover, nps];

    expect([...linkedCoverIdsForSelection(events, new Set([1]))]).toEqual([2]);
    expect(selectionDeleteExpansion(events, new Set([1]))).toEqual({
      hasSchemeChange: false,
      linkedCoverCount: 1,
    });
    expect(selectionDeleteExpansion(events, new Set([1, 2]))).toEqual({
      hasSchemeChange: false,
      linkedCoverCount: 0,
    });
    expect(selectionDeleteExpansion(events, new Set([1, 4]))).toEqual({
      hasSchemeChange: true,
      linkedCoverCount: 1,
    });
  });

  it("keeps linked cover sales untouched when a sibling vest survives", () => {
    const vestA = makeEv({ id: 1, event_type: "RSU_VEST", rsu_vest_key: "v1" });
    const vestB = makeEv({ id: 2, event_type: "RSU_VEST", rsu_vest_key: "v1" });
    const cover = makeEv({ id: 3, event_type: "SELL", linked_vest_key: "v1" });
    const events = [vestA, vestB, cover];

    expect(selectionDeleteExpansion(events, new Set([1])).linkedCoverCount).toBe(0);
    expect(singleDeleteConfirmPrompt(vestA, events)).toBe("Delete this transaction?");
    expect(selectionDeleteExpansion(events, new Set([1, 2])).linkedCoverCount).toBe(1);
  });

  it("formats single and bulk delete prompts and success messages", () => {
    const vest = makeEv({ id: 1, event_type: "RSU_VEST", rsu_vest_key: "v1" });
    const cover = makeEv({ id: 2, event_type: "SELL", linked_vest_key: "v1" });
    const nps = makeEv({ id: 3, nps_scheme_change: true });
    const plain = makeEv({ id: 4 });
    const events = [vest, cover, nps, plain];

    expect(singleDeleteConfirmPrompt(nps, events)).toMatch(/NPS scheme change/);
    expect(singleDeleteConfirmPrompt(vest, events)).toMatch(/linked cover sales/);
    expect(singleDeleteConfirmPrompt(plain, events)).toBe("Delete this transaction?");

    expect(singleDeleteSuccessMessage(nps)).toMatch(/NPS scheme change/);
    expect(singleDeleteSuccessMessage(plain)).toBe("Deleted transaction #4.");
    expect(bulkDeleteSuccessMessage(2, { hasSchemeChange: false, linkedCoverCount: 0 })).toBe(
      "Deleted 2 selected transaction(s)."
    );
    expect(bulkDeleteSuccessMessage(1, { hasSchemeChange: false, linkedCoverCount: 2 })).toBe(
      "Deleted 1 selected transaction(s) and 2 linked cover sale(s)."
    );
    expect(bulkDeleteSuccessMessage(2, { hasSchemeChange: true, linkedCoverCount: 0 })).toMatch(
      /NPS scheme change/
    );
  });
});
