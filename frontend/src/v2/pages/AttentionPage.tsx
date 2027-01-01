import React from "react";
import type { components } from "../../api/schema";
import { LoadError } from "../components/LoadError";
import { Money } from "../../components/money/Money";
import { OverviewMarginNotes } from "../adapted/components/overview/OverviewMarginNotes";
import { Button, Card } from "../../components/ui";
import { useLoaded } from "../hooks/useLoaded";
import type { OverviewNavigate } from "../lib/navigate";
import { maskInrText } from "../../lib/privacy";
import { PlanDue } from "../components/planning/PlanBlock";

type AttentionResponse = components["schemas"]["AttentionResponse"];
type Item = AttentionResponse["items"][number];
type OverviewResponse = components["schemas"]["OverviewResponse"];
type MetaResponse = components["schemas"]["MetaResponse"];

export interface AttentionPageProps {
  data: OverviewResponse;
  attention: { data: AttentionResponse | null; failed: string | null; retry: () => void };
  privacy: boolean;
  onOpenPath: (path: string) => void;
  onNavigate: OverviewNavigate;
  onDismissNote: (noteKey: string, action: "dismiss" | "snooze") => void;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

const Row: React.FC<{ item: Item } & Pick<AttentionPageProps, "privacy" | "onOpenPath" | "onDismissNote">> = ({
  item,
  privacy,
  onOpenPath,
  onDismissNote,
}) => (
  <li className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-rule px-3 py-2 text-base last:border-b-0">
    <div className="min-w-0">
      <span>
        {item.text}
        {item.amount !== null && (
          <>
            : <Money value={item.amount} privacy={privacy} />
          </>
        )}
      </span>
      {item.detail && (
        <p className="text-sm text-ink-muted">{privacy ? maskInrText(item.detail) : item.detail}</p>
      )}
    </div>
    <span className="flex flex-wrap items-center gap-x-2">
      {item.note_key !== null && (
        <>
          <Button
            variant="ghost"
            size="sm"
            aria-label={`Snooze for 14 days: ${item.text}`}
            onClick={() => onDismissNote(item.note_key!, "snooze")}
          >
            Snooze 14d
          </Button>
          <Button
            variant="ghost"
            size="sm"
            aria-label={`Dismiss: ${item.text}`}
            onClick={() => onDismissNote(item.note_key!, "dismiss")}
          >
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

/** What needs someone to act, then what is only worth knowing. The menu counts the first. */
export const AttentionPage: React.FC<AttentionPageProps> = ({
  data,
  attention,
  privacy,
  onOpenPath,
  onNavigate,
  onDismissNote,
}) => {
  const meta = useLoaded<MetaResponse>("/api/meta", data);
  const waiting = (meta.data?.pending_review_count ?? 0) + (meta.data?.other_alert_count ?? 0);
  const { items, undated_deposits: undated } = attention.data ?? { items: [], undated_deposits: 0 };
  const acted = new Set(items.map((i) => i.note_key));
  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold tracking-tight">Attention</h1>
      <section className="min-w-0 space-y-2">
        <h2 className="text-lg font-semibold tracking-tight">Needs my attention</h2>
        {attention.failed ? (
          <LoadError
            title="What needs attention couldn't be checked"
            message={attention.failed}
            onRetry={attention.retry}
          />
        ) : !attention.data ? (
          <p role="status" className="text-sm text-ink-muted">
            Checking…
          </p>
        ) : items.length === 0 ? (
          <p className="text-sm text-ink-muted">Nothing needs your attention.</p>
        ) : (
          <Card>
            <ul>
              {items.map((item) => (
                <Row key={item.key} {...{ item, privacy, onOpenPath, onDismissNote }} />
              ))}
            </ul>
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
            <Button variant="link" size="sm" onClick={meta.retry}>
              Try again
            </Button>
          </p>
        ) : (
          waiting > 0 && (
            <p className="text-sm text-ink-muted">
              {count(waiting, "more item waits", "more items wait")} in the Inbox, for the whole family.{" "}
              <Button variant="link" size="sm" onClick={() => onOpenPath("/inbox")}>
                Open Inbox →
              </Button>
            </p>
          )
        )}
      </section>
      <PlanDue privacy={privacy} />
      <OverviewMarginNotes
        data={{ ...data, risk_notes: data.risk_notes.filter((n) => !acted.has(n.note_key)) }}
        privacy={privacy}
        onDismissNote={onDismissNote}
        onNavigate={onNavigate}
      />
    </div>
  );
};
