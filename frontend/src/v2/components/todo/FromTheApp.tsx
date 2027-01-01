import React, { useId, useState } from "react";
import type { components } from "../../../api/schema";
import { Money } from "../../../components/money/Money";
import { Button, Card } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
import { maskInrText } from "../../../lib/privacy";
import { OverviewMarginNotes } from "../../adapted/components/overview/OverviewMarginNotes";
import { useLoaded } from "../../hooks/useLoaded";
import type { OverviewNavigate } from "../../lib/navigate";
import { LoadError } from "../LoadError";

type AttentionResponse = components["schemas"]["AttentionResponse"];
type Item = AttentionResponse["items"][number];
type OverviewResponse = components["schemas"]["OverviewResponse"];
type MetaResponse = components["schemas"]["MetaResponse"];

export interface FromTheAppProps {
  /** Summary's figures for the chosen person, or null until they are loaded. */
  data: OverviewResponse | null;
  attention: { data: AttentionResponse | null; failed: string | null; retry: () => void };
  privacy: boolean;
  onOpenPath: (path: string) => void;
  onNavigate: OverviewNavigate;
  onDismissNote: (noteKey: string, action: "dismiss" | "snooze") => void;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

const Row: React.FC<{ item: Item } & Pick<FromTheAppProps, "privacy" | "onOpenPath" | "onDismissNote">> = ({
  item, privacy, onOpenPath, onDismissNote,
}) => (
  <li className="flex flex-wrap items-center justify-between gap-x-4 px-3 py-1 text-base">
    <div className="min-w-0">
      <span>
        {item.text}
        {item.amount !== null && <>: <Money value={item.amount} privacy={privacy} /></>}
      </span>
      {item.detail && <p className="text-sm text-ink-muted">{privacy ? maskInrText(item.detail) : item.detail}</p>}
    </div>
    <span className="flex flex-wrap items-center gap-x-2">
      {item.note_key !== null && (
        <>
          <Button variant="ghost" size="sm" aria-label={`Snooze for 14 days: ${item.text}`} onClick={() => onDismissNote(item.note_key!, "snooze")}>
            Snooze 14d
          </Button>
          <Button variant="ghost" size="sm" aria-label={`Dismiss: ${item.text}`} onClick={() => onDismissNote(item.note_key!, "dismiss")}>
            Dismiss
          </Button>
        </>
      )}
      <Button variant="link" size="sm" onClick={() => onOpenPath(item.link_path)}>
        {item.link_label} →
      </Button>
    </span>
  </li>
);

/**
 * What the app itself found that needs someone to act: missing prices or statements, things that don't
 * match, deposits due soon. Under it, closed, what is only worth knowing.
 */
export const FromTheApp: React.FC<FromTheAppProps> = ({ data, attention, privacy, onOpenPath, onNavigate, onDismissNote }) => {
  const meta = useLoaded<MetaResponse>(data ? "/api/meta" : null, data);
  const [known, setKnown] = useState(false);
  const id = useId();
  const waiting = (meta.data?.pending_review_count ?? 0) + (meta.data?.other_alert_count ?? 0);
  const { items, undated_deposits: undated } = attention.data ?? { items: [], undated_deposits: 0 };
  const acted = new Set(items.map((i) => i.note_key));
  const notes = data?.risk_notes.filter((n) => !acted.has(n.note_key)) ?? [];
  return (
    <section aria-labelledby={`${id}-t`} className="min-w-0 space-y-1.5">
      <h2 id={`${id}-t`} className="cv-eyebrow">
        From the app{items.length > 0 && <span className="font-mono-figure"> · {items.length}</span>}
      </h2>
      {attention.failed ? (
        <LoadError title="What needs attention couldn't be checked" message={attention.failed} onRetry={attention.retry} />
      ) : !attention.data ? (
        <p role="status" className="text-sm text-ink-muted">Checking…</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-ink-muted">Nothing needs your attention.</p>
      ) : (
        <Card as="ul" className="divide-y divide-rule">
          {items.map((item) => <Row key={item.key} {...{ item, privacy, onOpenPath, onDismissNote }} />)}
        </Card>
      )}
      {undated > 0 && (
        <p className="text-sm text-ink-muted">
          {count(undated, "fixed deposit has", "fixed deposits have")} no maturity date saved, so{" "}
          {undated === 1 ? "it isn't" : "they aren't"} checked here.
        </p>
      )}
      {meta.failed ? (
        <p role="alert" className="text-sm text-error">
          Couldn&apos;t check the Inbox.{" "}
          <Button variant="link" size="sm" onClick={meta.retry}>Try again</Button>
        </p>
      ) : (
        waiting > 0 && (
          <p className="text-sm text-ink-muted">
            {count(waiting, "more item waits", "more items wait")} in the Inbox, for the whole family.{" "}
            <Button variant="link" size="sm" onClick={() => onOpenPath("/inbox")}>Open Inbox →</Button>
          </p>
        )
      )}
      {data && notes.length > 0 && (
        <>
          <Button
            variant="ghost" size="sm" className="-ml-2.5" aria-expanded={known} aria-controls={`${id}-k`}
            icon={known ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
            onClick={() => setKnown((was) => !was)}
          >
            Worth knowing ({notes.length})
          </Button>
          <div id={`${id}-k`} hidden={!known} className="max-w-3xl">
            {known && (
              <OverviewMarginNotes data={{ ...data, risk_notes: notes }} privacy={privacy} onDismissNote={onDismissNote} onNavigate={onNavigate} />
            )}
          </div>
        </>
      )}
    </section>
  );
};
