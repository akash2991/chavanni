import type { components } from "../api/schema";

type RecentEventDto = components["schemas"]["RecentEventDto"];

export type EventSelectionItem = Pick<
  RecentEventDto,
  "id" | "event_type" | "instrument_id" | "owner_pan" | "nps_scheme_change" | "rsu_vest_key" | "linked_vest_key"
>;

export interface DeleteExpansion {
  hasSchemeChange: boolean;
  linkedCoverCount: number;
}

function ownerPanKey(ev: Pick<EventSelectionItem, "owner_pan">): string {
  return ev.owner_pan ?? "";
}

/** Cover SELL rows that would be deleted alongside the given RSU vest selection. */
export function linkedCoverIdsForSelection(
  events: readonly EventSelectionItem[],
  selectedIds: ReadonlySet<number>
): Set<number> {
  const coverIds = new Set<number>();
  for (const ev of events) {
    if (!selectedIds.has(ev.id) || ev.event_type !== "RSU_VEST" || !ev.rsu_vest_key) continue;
    const key = ev.rsu_vest_key;
    const pan = ownerPanKey(ev);
    const hasSurvivingVest = events.some(
      (other) =>
        !selectedIds.has(other.id) &&
        other.event_type === "RSU_VEST" &&
        other.instrument_id === ev.instrument_id &&
        ownerPanKey(other) === pan &&
        other.rsu_vest_key === key
    );
    if (hasSurvivingVest) continue;
    for (const other of events) {
      if (
        !selectedIds.has(other.id) &&
        other.event_type === "SELL" &&
        other.instrument_id === ev.instrument_id &&
        ownerPanKey(other) === pan &&
        other.linked_vest_key === key
      ) {
        coverIds.add(other.id);
      }
    }
  }
  return coverIds;
}

/** Summarize NPS scheme-change and RSU cover-sale deletion expansions for a selection. */
export function selectionDeleteExpansion(
  events: readonly EventSelectionItem[],
  selectedIds: ReadonlySet<number>
): DeleteExpansion {
  const hasSchemeChange = events.some((ev) => selectedIds.has(ev.id) && Boolean(ev.nps_scheme_change));
  const linkedCoverCount = linkedCoverIdsForSelection(events, selectedIds).size;
  return { hasSchemeChange, linkedCoverCount };
}

/** Confirmation prompt shown inline before deleting one transaction. */
export function singleDeleteConfirmPrompt(
  ev: EventSelectionItem,
  allEvents: readonly EventSelectionItem[]
): string {
  if (ev.nps_scheme_change) {
    return "Delete the whole NPS scheme change (all its rows)?";
  }
  if (linkedCoverIdsForSelection(allEvents, new Set([ev.id])).size > 0) {
    return "Delete this RSU vest and its linked cover sales?";
  }
  return "Delete this transaction?";
}

/** Success status message after deleting one transaction. */
export function singleDeleteSuccessMessage(
  ev: Pick<EventSelectionItem, "id" | "nps_scheme_change">
): string {
  return ev.nps_scheme_change
    ? "Deleted the whole NPS scheme change (all its rows)."
    : `Deleted transaction #${ev.id}.`;
}

/** Success status message after deleting multiple transactions. */
export function bulkDeleteSuccessMessage(
  selectedCount: number,
  expansion: DeleteExpansion
): string {
  if (expansion.hasSchemeChange) {
    return "Deleted the selected transactions, including every row of each NPS scheme change.";
  }
  if (expansion.linkedCoverCount > 0) {
    return `Deleted ${selectedCount} selected transaction(s) and ${expansion.linkedCoverCount} linked cover sale(s).`;
  }
  return `Deleted ${selectedCount} selected transaction(s).`;
}
