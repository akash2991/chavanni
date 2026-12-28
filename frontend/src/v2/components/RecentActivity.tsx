import { Dialog } from "@base-ui/react/dialog";
import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Money } from "../../components/money/Money";
import { Button, IconButton } from "../../components/ui";
import { X } from "../../components/ui/icons";
import { hidesEventUnitsAndPrice, showsEventAmount } from "../../lib/holdingsPanel";
import { formatDayMonth } from "../../lib/istDate";
import { eventTypeLabel } from "../../lib/labels";
import { unitsText } from "../../lib/units";
import type { OverviewNavigate } from "../lib/navigate";

type Event = components["schemas"]["RecentEventDto"];

/** The events of each day, in the order they came. */
function byDay(events: Event[]): [string, Event[]][] {
  const days = new Map<string, Event[]>();
  for (const event of events) days.set(event.trade_date, [...(days.get(event.trade_date) ?? []), event]);
  return [...days];
}

const EventRow: React.FC<{ event: Event; privacy: boolean; onOpen: () => void }> = ({ event, privacy, onOpen }) => (
  <button
    type="button"
    onClick={onOpen}
    className="block w-full px-4 py-2.5 text-left text-sm motion-colors hover:bg-surface-hover"
  >
    <span className="flex items-start justify-between gap-3">
      <span className="min-w-0 break-words font-semibold">{event.instrument_name}</span>{" "}
      <span className="shrink-0 font-semibold tabular-nums">
        {showsEventAmount(event) ? <Money value={event.amount} privacy={privacy} currency={event.currency} /> : "—"}
      </span>
    </span>{" "}
    <span className="flex items-start justify-between gap-3 text-xs text-ink-muted">
      <span className="min-w-0 break-words">
        {eventTypeLabel(event.event_type)} · {event.account_label}
      </span>{" "}
      {!hidesEventUnitsAndPrice(event) && <span className="shrink-0 tabular-nums">{unitsText(event.quantity)}</span>}
    </span>
    {event.statement_note && <span className="block text-xs text-ink-muted">{event.statement_note}</span>}
  </button>
);

/** A tab on the right edge that slides the latest entries over the page. On a phone, a button. */
const RecentActivity: React.FC<{ events: Event[]; privacy: boolean; onNavigate: OverviewNavigate }> = ({
  events,
  privacy,
  onNavigate,
}) => {
  const [open, setOpen] = useState(false);
  if (events.length === 0) return null;
  const go = (instrumentId?: number) => {
    setOpen(false);
    onNavigate("holdings", instrumentId === undefined ? undefined : { instrumentId });
  };
  return (
    <Dialog.Root open={open} onOpenChange={(next) => setOpen(next)}>
      {/* No wider than the page's own margin, so it covers no figure. */}
      <Dialog.Trigger
        className="flex min-h-10 w-full items-center justify-center rounded-control border border-rule-strong bg-surface-raised px-3 text-sm text-ink motion-colors hover:bg-surface-hover md:fixed md:right-0 md:top-1/2 md:z-(--z-chrome) md:w-6 md:-translate-y-1/2 md:rounded-r-none md:border-r-0 md:px-0 md:py-3 md:text-xs md:[writing-mode:vertical-rl]"
      >
        Recent activity
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-(--z-dialog) bg-scrim motion-fade data-starting-style:opacity-0 data-ending-style:opacity-0 motion-reduce:transition-none" />
        <Dialog.Popup className="fixed inset-y-0 right-0 z-(--z-dialog) flex w-[min(420px,calc(100vw-32px))] flex-col border-l border-rule-strong bg-surface-raised text-ink shadow-overlay outline-none motion-enter data-starting-style:opacity-0 data-ending-style:opacity-0 motion-reduce:transition-none">
          <div className="flex items-center justify-between gap-3 border-b border-rule px-4 py-3">
            <Dialog.Title className="text-lg font-semibold">Recent activity</Dialog.Title>
            <Dialog.Close
              render={
                <IconButton label="Close" size="sm">
                  <X />
                </IconButton>
              }
            />
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto" tabIndex={0} role="region" aria-label="Latest entries">
            {byDay(events).map(([day, entries]) => (
              <section key={day} aria-label={formatDayMonth(day)}>
                <h3 className="bg-surface px-4 py-1.5 text-xs text-ink-muted">{formatDayMonth(day)}</h3>
                <div className="divide-y divide-rule">
                  {entries.map((event) => (
                    <EventRow key={event.id} event={event} privacy={privacy} onOpen={() => go(event.instrument_id)} />
                  ))}
                </div>
              </section>
            ))}
          </div>
          <div className="border-t border-rule px-4 py-2 text-center">
            <Button variant="link" size="sm" onClick={() => go()}>
              Open full ledger →
            </Button>
          </div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
};

export default RecentActivity;
