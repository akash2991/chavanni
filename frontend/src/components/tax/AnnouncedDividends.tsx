import React, { useCallback, useEffect, useId, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { ApiError, apiJson, apiResponse } from "../../lib/api";
import { rupeesInput } from "../../lib/eventEdit";
import { formatDayMonth, todayIst } from "../../lib/istDate";
import { maskPanText, panById } from "../../lib/pan";
import { screenText } from "../../lib/privacy";
import { makeSaveKey } from "../../lib/saveKey";
import { formatUnits } from "../../lib/units";
import { ResultMessage } from "../common/ResultMessage";
import { Money } from "../money/Money";
import { Badge, Button, buttonClass, Callout, Card, Checkbox, Input, type Tone } from "../ui";

type PanDto = components["schemas"]["PanDto"];
type Announced = components["schemas"]["AnnouncedDividendsResponse"];
type Coverage = Announced["coverage"];
type Row = components["schemas"]["AnnouncedDividendDto"];
type RecordRequest = components["schemas"]["RecordAnnouncedDividendsRequest"];

const STATUS: Record<Row["status"], { label: string; tone: Tone }> = {
  recorded: { label: "Recorded", tone: "gain" },
  possibly_recorded: { label: "Possibly recorded", tone: "warning" },
  not_recorded: { label: "Not recorded", tone: "neutral" },
};

/** What the person has typed for one row. A field that is absent hasn't been touched. */
interface Draft {
  receivedOn?: string;
  gross?: string;
  /** The dividends that were on screen when the person said this one is different. */
  differentFrom?: string;
}

interface Problem {
  field: "date" | "gross" | "confirm";
  text: string;
}

/**
 * The dividend itself: announcement ids can change when the feed's tables are rebuilt.
 * A sync can also move a dividend to another share, and what was typed isn't for that one.
 */
const rowKey = (row: Row) =>
  [
    row.account_id,
    row.instrument_id,
    row.symbol,
    row.ex_date ?? `record ${row.record_date}`,
    row.raw_purpose,
  ].join("|");

const announcedFor = (row: Row) =>
  row.ex_date
    ? `ex-date ${formatDayMonth(row.ex_date)}`
    : row.record_date
      ? `record date ${formatDayMonth(row.record_date)}, no ex-date given`
      : "no ex-date given";

const rowName = (row: Row) =>
  `${row.instrument_name}, ${announcedFor(row)}, ${maskPanText(row.account_label)}`;

const matchIds = (row: Row) => row.matches.map((m) => m.event_id).join(",");
const isConfirmed = (row: Row, draft: Draft) => draft.differentFrom === matchIds(row);
const grossText = (row: Row, draft: Draft) => draft.gross ?? row.gross_amount ?? "";

const isFilledIn = (row: Row, draft: Draft) =>
  Boolean(draft.receivedOn) ||
  grossText(row, draft) !== (row.gross_amount ?? "") ||
  (row.status === "possibly_recorded" && isConfirmed(row, draft));

const dividends = (count: number) => `${count} ${count === 1 ? "dividend" : "dividends"}`;

function findProblem(row: Row, draft: Draft, privacy: boolean): Problem | null {
  const day = draft.receivedOn;
  const from = row.ex_date ?? row.record_date;
  if (!day) return { field: "date", text: "Enter the date received, or clear this row." };
  if (day > todayIst()) return { field: "date", text: "The date received can't be after today." };
  if (from && day < from) {
    const what = row.ex_date ? "ex-date" : "record date";
    return {
      field: "date",
      text: `The date received can't be before the ${what}, ${formatDayMonth(from)}.`,
    };
  }
  const gross = rupeesInput(grossText(row, draft));
  if (!/^\d+(\.\d{1,2})?$/.test(gross) || !/[1-9]/.test(gross)) {
    return {
      field: "gross",
      text: privacy
        ? "Turn off privacy mode to enter the gross amount."
        : "Enter a gross amount above zero, such as 1250.50.",
    };
  }
  if (row.status === "possibly_recorded" && !isConfirmed(row, draft)) {
    return { field: "confirm", text: "Tick this to add it, or clear this row." };
  }
  return null;
}

interface RowProps {
  row: Row;
  draft: Draft;
  problem: Problem | null;
  privacy: boolean;
  /** The table and the phone cards are both on the page, so each needs its own ids. */
  id: string;
  onChange: (changed: Draft) => void;
}

const isOpen = (row: Row) => !row.dismissed && row.status !== "recorded";

const ProblemText: React.FC<{ show: Problem["field"]; problem: Problem | null; id: string }> = ({
  show,
  problem,
  id,
}) =>
  problem?.field === show ? (
    <p id={`${id}-problem`} className="mt-1 text-xs text-error text-left">
      {problem.text}
    </p>
  ) : null;

const inputProblem = (field: Problem["field"], problem: Problem | null, id: string) =>
  problem?.field === field
    ? { "aria-invalid": true, "aria-describedby": `${id}-problem` }
    : {};

const ShareCell: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => (
  <div className="min-w-0 space-y-0.5">
    <div className="font-semibold break-words">{row.instrument_name}</div>
    <div className="text-xs text-ink-muted">
      {announcedFor(row).replace(/^./, (first) => first.toUpperCase())}
    </div>
    <div className="text-xs text-ink-muted break-words">
      {/* The amount per share is in NSE's words too. */}
      NSE: {privacy ? row.raw_purpose.replace(/\d+(?:\.\d+)?/g, "•••") : row.raw_purpose}
    </div>
    {row.unknown_reason && (
      <p className="text-xs text-warning">{screenText(row.unknown_reason, privacy)}</p>
    )}
    {isOpen(row) && row.may_need_approval && (
      <p className="text-xs text-ink-muted">May need shareholder approval</p>
    )}
  </div>
);

const AccountCell: React.FC<{ row: Row; person: string | null }> = ({ row, person }) => (
  <div className="break-words">
    {maskPanText(row.account_label)}
    {person && <div className="text-xs text-ink-muted">{person}</div>}
  </div>
);

const PerShare: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => (
  <Money
    value={row.amount_per_share}
    privacy={privacy}
    decimals={Math.max(2, row.amount_per_share?.split(".")[1]?.length ?? 0)}
  />
);

const Matches: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => (
  <ul className="text-sm space-y-0.5">
    {row.matches.map((match) => (
      <li key={match.event_id}>
        {formatDayMonth(match.received_on)}:{" "}
        <Money value={match.amount} privacy={privacy} decimals={2} />
        {match.account_id !== row.account_id && " in another account"}
      </li>
    ))}
  </ul>
);

const StatusCell: React.FC<RowProps> = ({ row, draft, problem, privacy, id, onChange }) => (
  <div className="space-y-1">
    <Badge tone={STATUS[row.status].tone}>{STATUS[row.status].label}</Badge>
    {row.status === "possibly_recorded" && (
      <>
        <p className="text-xs text-ink-muted">This may be it:</p>
        <Matches row={row} privacy={privacy} />
      </>
    )}
    {row.status === "possibly_recorded" && isOpen(row) && (
      <>
        <Checkbox
          className="relative"
          checked={isConfirmed(row, draft)}
          onCheckedChange={(ticked) =>
            onChange({ differentFrom: ticked ? matchIds(row) : undefined })
          }
          label={
            <>
              This is a different dividend
              <span className="sr-only">: {rowName(row)}</span>
            </>
          }
        />
        <ProblemText show="confirm" problem={problem} id={id} />
      </>
    )}
  </div>
);

const GrossCell: React.FC<RowProps> = ({ row, draft, problem, privacy, id, onChange }) => (
  <>
    {isOpen(row) && !privacy ? (
      <Input
        size="sm"
        type="text"
        inputMode="decimal"
        autoComplete="off"
        className="text-right"
        aria-label={`Gross amount in rupees: ${rowName(row)}`}
        placeholder="—"
        value={grossText(row, draft)}
        onChange={(e) => onChange({ gross: e.target.value })}
        {...inputProblem("gross", problem, id)}
      />
    ) : (
      <Money
        value={isOpen(row) ? rupeesInput(grossText(row, draft)) : row.gross_amount}
        privacy={privacy}
        decimals={2}
      />
    )}
    <ProblemText show="gross" problem={problem} id={id} />
  </>
);

const DateCell: React.FC<RowProps> = ({ row, draft, problem, privacy, id, onChange }) => {
  if (row.status === "recorded") return <Matches row={row} privacy={privacy} />;
  if (!isOpen(row)) return <>—</>;
  return (
    <>
      <Input
        size="sm"
        type="date"
        aria-label={`Date received: ${rowName(row)}`}
        min={row.ex_date ?? row.record_date ?? undefined}
        max={todayIst()}
        value={draft.receivedOn ?? ""}
        onChange={(e) => onChange({ receivedOn: e.target.value })}
        {...inputProblem("date", problem, id)}
      />
      <ProblemText show="date" problem={problem} id={id} />
    </>
  );
};

const CoverageNote: React.FC<{ coverage: Coverage }> = ({ coverage }) => (
  <>
    {coverage.starts_on && (
      <p className="text-sm text-ink-muted">
        Covers NSE&apos;s daily files from {formatDayMonth(coverage.starts_on)}
        {coverage.last_file_on !== coverage.starts_on &&
          coverage.last_file_on &&
          ` to ${formatDayMonth(coverage.last_file_on)}`}
        . Earlier dividends aren&apos;t listed.
      </p>
    )}
    {coverage.gaps.length > 0 && (
      <Callout tone="warning" title="Some dividends may be missing">
        No NSE files were read between{" "}
        {coverage.gaps
          .map((gap) => `${formatDayMonth(gap.after)} and ${formatDayMonth(gap.before)}`)
          .join(", or between ")}
        .
      </Callout>
    )}
  </>
);

const NothingListed: React.FC<{ coverage: Coverage; hidden: number }> = ({ coverage, hidden }) => (
  <Card className="p-4 space-y-2 text-base text-ink-muted">
    {coverage.starts_on === null ? (
      <>
        <p>
          No NSE files have been read for dividends yet. After the next sync, dividends announced on
          shares you held will appear here, and you can add the ones you received.
        </p>
        <p>
          Chavanni reads NSE&apos;s daily file when it syncs corporate actions. Choose Sync feeds on
          the Summary page, and check in Settings that the corporate-action sync is on.
        </p>
        <a href="#settings?tab=system" className={buttonClass("secondary", "sm")}>
          Open Sync &amp; Backups
        </a>
      </>
    ) : hidden > 0 ? (
      <p>Nothing left to add. The recorded and dismissed dividends are hidden.</p>
    ) : (
      <p>No dividends have been announced on shares you held in this time.</p>
    )}
  </Card>
);

const JSON_POST = { method: "POST", headers: { "Content-Type": "application/json" } };
const errorText = (error: unknown, fallback: string) =>
  error instanceof Error && error.message ? error.message : fallback;

interface AnnouncedDividendsProps {
  pans: PanDto[];
  /** Opaque `pan_id` in scope ("" for the family). Give each scope its own `key`. */
  panId: string;
  privacy: boolean;
  /** The list is read again whenever this changes, such as after a sync or an edit elsewhere. */
  refreshKey: unknown;
  /** Loads the page's income figures again after dividends are added. */
  onSaved: () => Promise<void>;
}

/** Dividends NSE announced on shares held before the ex-date, to add once the money arrives (#381). */
export const AnnouncedDividends: React.FC<AnnouncedDividendsProps> = ({
  pans,
  panId,
  privacy,
  refreshKey,
  onSaved,
}) => {
  const [data, setData] = useState<Announced | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [showRecorded, setShowRecorded] = useState(false);
  const [showDismissed, setShowDismissed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [changingRow, setChangingRow] = useState<string | null>(null);
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const latestLoad = useRef(0);
  // The same rows keep their key, so a retry is safe. Changed rows are a new save.
  const attempt = useRef<{ rows: string; key: string } | null>(null);
  const uid = useId();

  const load = useCallback(async () => {
    const mine = ++latestLoad.current;
    try {
      const answer = await apiJson<Announced>(
        `/api/dividend-announcements${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}`
      );
      if (mine !== latestLoad.current) return;
      setData(answer);
      setLoadError(null);
    } catch (error) {
      if (mine !== latestLoad.current) return;
      setLoadError(errorText(error, "Could not load the announced dividends."));
    }
  }, [panId]);

  useEffect(() => {
    void load();
    return () => {
      latestLoad.current += 1;
    };
  }, [load, refreshKey]);

  const clearDrafts = (keys: string[]) =>
    setDrafts((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([key]) => !keys.includes(key)))
    );

  const rows = data?.rows ?? [];
  const recordedCount = rows.filter((r) => !r.dismissed && r.status === "recorded").length;
  const dismissedCount = rows.filter((r) => r.dismissed).length;
  const shown = rows
    .filter((r) => (r.dismissed ? showDismissed : r.status !== "recorded" || showRecorded))
    .map((row) => {
      const key = rowKey(row);
      const draft = drafts[key] ?? {};
      const filledIn = isOpen(row) && isFilledIn(row, draft);
      return {
        row,
        key,
        id: `${row.announcement_id}-${row.account_id}`,
        draft,
        filledIn,
        problem: filledIn ? findProblem(row, draft, privacy) : null,
        onChange: (changed: Draft) =>
          setDrafts((prev) => ({ ...prev, [key]: { ...prev[key], ...changed } })),
      };
    });
  const filled = shown.filter((r) => r.filledIn);
  const incomplete = filled.filter((r) => r.problem).length;

  const fail = async (error: unknown, fallback: string) => {
    setResult({ tone: "error", text: errorText(error, fallback) });
    // The list on screen is out of date. What was typed stays.
    if (error instanceof ApiError && (error.status === 409 || error.status === 404)) await load();
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (saving || filled.length === 0 || incomplete > 0) return;
    const entries: RecordRequest["rows"] = filled.map(({ row, draft }) => ({
      announcement_id: row.announcement_id,
      account_id: row.account_id,
      instrument_id: row.instrument_id,
      received_on: draft.receivedOn ?? "",
      gross_amount: rupeesInput(grossText(row, draft)),
      // The tick holds only while these are the matches it was given for.
      confirmed_event_ids:
        row.status === "possibly_recorded" && isConfirmed(row, draft)
          ? row.matches.map((match) => match.event_id)
          : [],
    }));
    const sent = JSON.stringify(entries);
    if (attempt.current?.rows !== sent) attempt.current = { rows: sent, key: makeSaveKey() };
    const body: RecordRequest = { save_key: attempt.current.key, rows: entries };
    setSaving(true);
    setResult(null);
    try {
      await apiJson("/api/dividend-announcements/record", {
        ...JSON_POST,
        body: JSON.stringify(body),
      });
    } catch (error) {
      // A refused key stays refused, as when its dividends were deleted since. Start a new save.
      if (error instanceof ApiError && error.status === 409) attempt.current = null;
      await fail(
        error instanceof ApiError
          ? new ApiError(
              error.status,
              // This list is always on the page, so there is no form to close.
              error.message.replace(
                "Close this form and add it again",
                "Check the list, then press Add again"
              ),
              error.detail,
              error.body
            )
          : new Error(
              "Chavanni can't be reached. The dividends may already be saved; pressing Add again is safe."
            ),
        "Could not add the dividends."
      );
      setSaving(false);
      return;
    }
    attempt.current = null;
    clearDrafts(filled.map((r) => r.key));
    setResult({
      tone: "success",
      text: `Added ${dividends(entries.length)}. Chavanni counts ${entries.length === 1 ? "it" : "them"} in the financial year you received ${entries.length === 1 ? "it" : "them"}.`,
    });
    setSaving(false);
    // The rows that were just filled in go away, so the focus needs a place to stay.
    headingRef.current?.focus({ preventScroll: true });
    await Promise.all([load(), onSaved()]);
  };

  const setDismissed = async (row: Row, dismissed: boolean, button: HTMLButtonElement) => {
    const key = rowKey(row);
    setChangingRow(key);
    setResult(null);
    try {
      await apiResponse(`/api/dividend-announcements/${dismissed ? "dismiss" : "restore"}`, {
        ...JSON_POST,
        body: JSON.stringify({ announcement_id: row.announcement_id, account_id: row.account_id }),
      });
      clearDrafts([key]);
      setResult({
        tone: "success",
        text: dismissed
          ? `Dismissed ${row.instrument_name}. To bring it back, choose Show dismissed.`
          : `${row.instrument_name} is back in the list.`,
      });
      if (document.activeElement === button) headingRef.current?.focus({ preventScroll: true });
      await load();
    } catch (error) {
      await fail(error, "Could not change this row.");
    } finally {
      setChangingRow(null);
    }
  };

  const actions = ({ row, key, filledIn }: (typeof shown)[number]) => (
    <div className="flex flex-wrap gap-1">
      {filledIn && (
        <Button
          size="sm"
          variant="ghost"
          aria-label={`Clear what you entered: ${rowName(row)}`}
          onClick={(e) => {
            e.currentTarget.closest("[data-row]")?.querySelector<HTMLInputElement>("input[type=date]")?.focus();
            clearDrafts([key]);
          }}
        >
          Clear
        </Button>
      )}
      {(row.dismissed || isOpen(row)) && (
        <Button
          size="sm"
          variant="ghost"
          loading={changingRow === key}
          disabled={saving}
          aria-label={`${row.dismissed ? "Bring back" : "Dismiss"}: ${rowName(row)}`}
          onClick={(e) => void setDismissed(row, !row.dismissed, e.currentTarget)}
        >
          {row.dismissed ? "Bring back" : "Dismiss"}
        </Button>
      )}
    </div>
  );

  const personOf = (row: Row) =>
    !panId && pans.length > 1 && row.pan_id
      ? maskPanText(panById(pans, row.pan_id)?.label) || null
      : null;
  const units = (row: Row) => (row.units === null ? "—" : formatUnits(row.units));

  return (
    <section className="relative space-y-3" aria-labelledby={`${uid}-title`}>
      <div className="space-y-1">
        <h2
          id={`${uid}-title`}
          ref={headingRef}
          tabIndex={-1}
          className="text-md font-semibold cv-scroll-below-top-bar"
        >
          Dividends announced on shares you held
        </h2>
        <p className="text-sm text-ink-muted max-w-3xl">
          Enter the date you received a dividend to add it. This list isn&apos;t limited to the
          chosen financial year. Units are those held the day before the ex-date, and gross amounts are
          before TDS.
        </p>
        {data && <CoverageNote coverage={data.coverage} />}
      </div>

      {result && (
        <ResultMessage tone={result.tone} onDismiss={() => setResult(null)}>
          {screenText(result.text, privacy)}
        </ResultMessage>
      )}
      {loadError && (
        <Callout
          tone="error"
          title={data ? "This list may be out of date" : "Could not load the announced dividends"}
          action={
            <Button size="sm" onClick={() => void load()}>
              Try again
            </Button>
          }
        >
          {screenText(loadError, privacy)}
        </Callout>
      )}
      {!data && !loadError && (
        <p role="status" className="text-sm text-ink-muted">
          Loading announced dividends…
        </p>
      )}

      {(recordedCount > 0 || dismissedCount > 0) && (
        <div className="flex flex-wrap gap-2">
          {recordedCount > 0 && (
            <Button
              size="sm"
              aria-pressed={showRecorded}
              onClick={() => setShowRecorded((on) => !on)}
            >
              Show recorded ({recordedCount})
            </Button>
          )}
          {dismissedCount > 0 && (
            <Button
              size="sm"
              aria-pressed={showDismissed}
              onClick={() => setShowDismissed((on) => !on)}
            >
              Show dismissed ({dismissedCount})
            </Button>
          )}
        </div>
      )}

      {data && shown.length === 0 && (
        <NothingListed coverage={data.coverage} hidden={recordedCount + dismissedCount} />
      )}

      {shown.length > 0 && (
        <form noValidate onSubmit={save} className="space-y-3">
          {shown.some(({ row }) => isOpen(row) && row.may_need_approval) && (
            <Callout tone="info">
              A final dividend may still need shareholder approval. Add it only once the money
              arrives.
            </Callout>
          )}

          <Card
            className="hidden lg:block overflow-x-auto"
            tabIndex={0}
            aria-label="Announced dividends"
          >
            <table className="cv-ledger-table cv-ledger-table-compact">
              <thead>
                <tr>
                  <th className="cv-sticky-col">Share</th>
                  <th>Account</th>
                  <th className="num">Units held</th>
                  <th className="num">Per share</th>
                  <th className="num">Gross amount (₹)</th>
                  <th>Status</th>
                  <th>Date received</th>
                  <th>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {shown.map((item) => {
                  const cell: RowProps = { ...item, privacy, id: `${uid}-table-${item.id}` };
                  return (
                    <tr key={item.key} data-row="">
                      <td className="cv-sticky-col">
                        <div className="w-52">
                          <ShareCell row={item.row} privacy={privacy} />
                        </div>
                      </td>
                      <td>
                        <AccountCell row={item.row} person={personOf(item.row)} />
                      </td>
                      <td className="num">{units(item.row)}</td>
                      <td className="num">
                        <PerShare row={item.row} privacy={privacy} />
                      </td>
                      <td className="num">
                        <div className="w-28 ml-auto">
                          <GrossCell {...cell} />
                        </div>
                      </td>
                      <td>
                        <StatusCell {...cell} />
                      </td>
                      <td>
                        <div className="w-36">
                          <DateCell {...cell} />
                        </div>
                      </td>
                      <td>{actions(item)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Card>

          <div className="lg:hidden space-y-3">
            {shown.map((item) => {
              const cell: RowProps = { ...item, privacy, id: `${uid}-card-${item.id}` };
              return (
                <Card key={item.key} data-row="" className="p-4 space-y-3">
                  <ShareCell row={item.row} privacy={privacy} />
                  <StatusCell {...cell} />
                  <dl className="grid grid-cols-[minmax(0,1fr)_minmax(0,10rem)] items-start gap-x-3 gap-y-2 text-sm">
                    <dt className="text-ink-muted">Account</dt>
                    <dd className="text-right">
                      <AccountCell row={item.row} person={personOf(item.row)} />
                    </dd>
                    <dt className="text-ink-muted">Units held</dt>
                    <dd className="text-right">{units(item.row)}</dd>
                    <dt className="text-ink-muted">Per share</dt>
                    <dd className="text-right">
                      <PerShare row={item.row} privacy={privacy} />
                    </dd>
                    <dt className="text-ink-muted">Gross amount (₹)</dt>
                    <dd className="text-right">
                      <GrossCell {...cell} />
                    </dd>
                    <dt className="text-ink-muted">Date received</dt>
                    <dd className="text-right">
                      <DateCell {...cell} />
                    </dd>
                  </dl>
                  {actions(item)}
                </Card>
              );
            })}
          </div>

          {shown.some(({ row }) => isOpen(row)) && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              {/* Secondary, as the page's primary button is Download tax pack. */}
              <Button
                type="submit"
                loading={saving}
                disabled={filled.length === 0 || incomplete > 0}
              >
                {filled.length > 0 ? `Add ${dividends(filled.length)}` : "Add dividends"}
              </Button>
              <p role="status" className="text-sm text-ink-muted">
                {filled.length === 0
                  ? "Enter a date received first."
                  : incomplete > 0 &&
                    (incomplete === 1
                      ? "1 dividend isn't complete. The reason is in its row."
                      : `${incomplete} dividends aren't complete. The reason is in each row.`)}
              </p>
            </div>
          )}
        </form>
      )}
    </section>
  );
};
