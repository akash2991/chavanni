import React, { useContext, useLayoutEffect, useRef } from "react";
import type { components } from "../../api/schema";
import { formatDayMonth } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { QualityUiContext } from "../common/QualityBadge";
import { Money } from "../money/Money";
import { ExternalLink, FileText, Layers, Pencil } from "../ui/icons";
import { cx } from "../ui/cx";
import { BeforeAfter, noneHeld } from "./HoldingImpactList";
import "./reviewGrid.css";

const TITLE_SIZES = ["xl", "lg", "md"] as const;

// The headings below size a span, because some themes set every h2 and h3 to one size.
export const RequestTitle: React.FC<{
  /** Shrink a long title into a slot of fixed height, so nothing under it moves. */
  fit?: boolean;
  children: React.ReactNode;
}> = ({ fit = false, children }) => {
  const slot = useRef<HTMLHeadingElement>(null);
  const words = useRef<HTMLSpanElement>(null);
  const choose = () => {
    const box = slot.current;
    const text = words.current;
    if (!box || !text) return;
    text.dataset.size = "xl";
    const room = fit
      ? parseFloat(getComputedStyle(box).minHeight)
      : parseFloat(getComputedStyle(text).lineHeight) * 2;
    if (!room) return;
    for (const size of fit ? TITLE_SIZES : TITLE_SIZES.slice(0, 2)) {
      text.dataset.size = size;
      if (text.offsetHeight <= room + 1) break;
    }
  };
  const chooseRef = useRef(choose);
  chooseRef.current = choose;
  const fitted = useRef<string | null>(null);
  useLayoutEffect(() => {
    const text = words.current?.textContent ?? "";
    if (fitted.current === text) return;
    fitted.current = text;
    chooseRef.current();
  });
  // Fit again when the window, the theme or the typeface changes.
  useLayoutEffect(() => {
    if (!slot.current || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => chooseRef.current());
    watch.observe(slot.current);
    if (words.current) watch.observe(words.current);
    void document.fonts?.ready.then(() => chooseRef.current());
    return () => watch.disconnect();
  }, [fit]);
  return (
    <h2 ref={slot} className={cx(fit && "rv-title-slot")}>
      <span ref={words} className="rv-title block text-xl font-semibold text-balance wrap-anywhere">
        {children}
      </span>
    </h2>
  );
};

export const PartHeading: React.FC<{ tone?: "loss" | "lead"; children: React.ReactNode }> = ({
  tone,
  children,
}) => (
  <h3>
    <span
      className={cx(
        "block",
        tone === "lead" ? "text-md text-ink" : "text-sm",
        tone === "loss" && "text-loss",
        !tone && "text-ink-muted"
      )}
    >
      {children}
    </span>
  </h3>
);

/** Splits Chavanni's own "Company: action (date)" titles. A title an app wrote is left alone. */
export function splitOwnTitle(item: { producer: string; title: string }) {
  if (!item.producer.startsWith("builtin:")) return null;
  const m = /^(.+): (.+?)( needs details)? \((record date )?(\d{4}-\d{2}-\d{2})\)$/.exec(item.title);
  if (!m) return null;
  return {
    company: m[1],
    action: m[2].replace("->", "→"),
    day: `${m[4] ?? ""}${formatDayMonth(m[5])}`,
  };
}

/**
 * Whether Chavanni's own title says all that its operation's description does: the same ratio or
 * new ISIN, on the same day. Anything this doesn't recognise counts as not said.
 */
export function titleSaysOperation(title: string, description: string): boolean {
  const m =
    /^(?:(Split|Bonus) \S+ \((\S+?)(?::| for )(\S+?)\)|ISIN change \S+ → (\S+)) on (\d{4}-\d{2}-\d{2})$/.exec(
      description
    );
  if (!m) return false;
  const [, action, num, den, newIsin, day] = m;
  const said = newIsin ? `: ISIN change -> ${newIsin} (` : `: ${action} ${num}:${den} (`;
  return title.endsWith(`${said}${day})`);
}

export function requestKind(item: { kind: string; change_set_kind?: string | null }): string {
  if (item.kind === "statement") return "Statement";
  if (item.change_set_kind === "transaction") return "Transaction changes";
  if (item.change_set_kind === "same_security") return "Same security";
  return item.change_set_kind === "corporate_action" ? "Corporate action" : "Change set";
}

const STATES: Record<string, string> = {
  applied: "Applied",
  rejected: "Rejected",
  undone: "Undone",
  failed: "Failed",
};

/** What became of a request that is no longer pending. */
export const outcome = (item: { state: string }): string => STATES[item.state] ?? "Failed";

export const RequestIcon: React.FC<{ item: { kind: string; change_set_kind?: string | null } }> = ({
  item,
}) => {
  const Icon =
    item.kind === "statement" ? FileText : item.change_set_kind === "transaction" ? Pencil : Layers;
  return <Icon className="size-5 text-ink-muted" strokeWidth={1.5} aria-hidden="true" />;
};

const REFERENCE = "underline decoration-rule-strong decoration-1 underline-offset-4 hover:decoration-current";

/**
 * Opens a holding, or one of its transactions, without reloading the app. The Inbox is the whole
 * family's, so the link leaves a single person's view, which may not have the holding.
 */
export const HoldingLink: React.FC<{
  instrumentId: number | null | undefined;
  eventId?: number | null;
  className?: string;
  children: React.ReactNode;
}> = ({ instrumentId, eventId, className = REFERENCE, children }) => {
  const { navigate } = useContext(QualityUiContext);
  if (instrumentId == null) return <>{children}</>;
  const path = `/holdings?instrument=${instrumentId}${eventId == null ? "" : `&edit_event=${eventId}`}&scope=family`;
  return (
    <a
      href={path}
      title={eventId == null ? "Open this holding" : "Open this transaction"}
      className={className}
      onClick={(e) => {
        if (!navigate || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        navigate(path);
      }}
    >
      {children}
    </a>
  );
};

export const WebLink: React.FC<{ href: string; children: React.ReactNode }> = ({ href, children }) => (
  <a
    href={href}
    target="_blank"
    rel="noopener noreferrer"
    className="text-accent underline decoration-accent/40 underline-offset-4 hover:decoration-current [&_svg]:ml-1.5 [&_svg]:inline [&_svg]:size-3 [&_svg]:align-baseline"
  >
    {children}
    <ExternalLink aria-hidden="true" />
  </a>
);

/** Links the web addresses in a text. PANs are masked in the words, but not in where a link goes. */
export const TextWithLinks: React.FC<{ text: string }> = ({ text }) => (
  <>
    {text.split(/(https?:\/\/[^\s<>"“”]*[^\s<>"“”.,;:!?)\]])/).map((part, i) =>
      i % 2 === 1 ? (
        <WebLink key={i} href={part}>
          {maskPanText(part)}
        </WebLink>
      ) : (
        maskPanText(part)
      )
    )}
  </>
);

export const RequestRow: React.FC<{
  id: number;
  icon: React.ReactNode;
  name: string;
  fullName: string;
  selected: boolean;
  onSelect: () => void;
  meta?: React.ReactNode;
  /** Set for a finished request, which gets one small line: "Applied 27 Dec". */
  settled?: string;
}> = ({ id, icon, name, fullName, selected, onSelect, meta, settled }) => (
  <li>
    <button
      type="button"
      data-request={id}
      onClick={onSelect}
      aria-current={selected ? "true" : undefined}
      className={cx(
        "items-center rounded-r-item px-3 text-left motion-colors focus-visible:-outline-offset-2",
        settled ? "py-1.5 text-ink-muted" : "py-2.5",
        selected ? "bg-surface-hover shadow-mark" : "hover:bg-surface-hover"
      )}
    >
      <span className="flex justify-center">{icon}</span>
      <span className={cx("min-w-0", !settled && "col-span-2")}>
        <span
          title={fullName}
          className={cx("block truncate", settled ? "text-sm" : "text-md font-semibold", selected && "text-ink")}
        >
          {name}
        </span>
        {meta && <span className="block truncate text-sm text-ink-muted">{meta}</span>}
      </span>
      {settled && <span className="text-xs">{settled}</span>}
    </button>
  </li>
);

export const FigureRow: React.FC<{
  name: React.ReactNode;
  meta?: React.ReactNode;
  changes?: FieldChange[];
  figures?: React.ReactNode;
  tick?: React.ReactNode;
  /** Unticked, so it won't be applied. */
  off?: boolean;
  children?: React.ReactNode;
}> = ({ name, meta, changes = [], figures, tick, off = false, children }) => {
  return (
    <li
      className="rv-part rv-row"
      style={{ "--rv-lines": Math.max(changes.length, 1) } as React.CSSProperties}
    >
      <div className="rv-words">
        {tick && <label className="rv-tick flex cursor-pointer items-center">{tick}</label>}
        <span className="block min-w-0">
          <span className={cx("block text-md font-semibold wrap-anywhere", off && "text-ink-muted")}>
            {name}
          </span>
          {meta && <span className="block text-sm text-ink-muted">{meta}</span>}
        </span>
      </div>
      {changes.length > 0 && <FieldChanges changes={changes} off={off} />}
      {figures && <div className={cx("rv-block", off && "opacity-60")}>{figures}</div>}
      {children && <div className="space-y-1 pt-0.5 text-sm">{children}</div>}
    </li>
  );
};

const FIELD_NAMES: Record<string, string> = {
  quantity: "Units",
  trade_date: "Date",
  employer_tax_inr_per_share: "Employer tax per share",
};
const fieldName = (field: string) => {
  const words = field.replace(/_/g, " ");
  return FIELD_NAMES[field] ?? words.charAt(0).toUpperCase() + words.slice(1);
};

interface FieldChange {
  field: string;
  before: string;
  after: string;
  derived?: boolean;
}

const FieldChanges: React.FC<{ changes: FieldChange[]; off: boolean }> = ({ changes, off }) => (
  <dl className="rv-changes tabular-nums">
    {changes.map((c, i) => (
      <div key={i}>
        <dt className={cx("pr-2 text-xs text-ink-muted", off && "opacity-60")}>
          {fieldName(c.field)}
          {c.derived && <span className="ml-1.5">(derived)</span>}
        </dt>
        <dd className="rv-was text-sm text-ink-muted">{c.before}</dd>
        <dd className="rv-arrow text-sm text-ink-muted">
          <span role="img" aria-label="becomes">
            →
          </span>
        </dd>
        <dd className={cx("rv-now text-md font-semibold", off && "opacity-60")}>{c.after}</dd>
      </div>
    ))}
  </dl>
);

type Impact = components["schemas"]["ReviewOverallImpactDto"];
type AccountImpact = components["schemas"]["ReviewAccountImpactDto"];

export const TotalsImpact: React.FC<{
  impact: Impact;
  accounts: AccountImpact[] | undefined;
  privacy: boolean;
}> = ({ impact, accounts, privacy }) => {
  const totals = [
    {
      label: "Cost basis",
      word: "cost",
      before: impact.before_cost,
      after: impact.after_cost,
      delta: impact.delta_cost,
      noneBefore: noneHeld(accounts, "before_units"),
      noneAfter: noneHeld(accounts, "after_units"),
    },
    {
      label: "Realized gains",
      word: "realized gains",
      before: impact.before_realized_gain,
      after: impact.after_realized_gain,
      delta: impact.delta_realized_gain,
    },
    {
      label: "Estimated tax",
      word: "estimated tax",
      before: impact.before_estimated_tax,
      after: impact.after_estimated_tax,
      delta: impact.delta_estimated_tax,
    },
  ];
  // An unknown total is never called unchanged.
  const same = (t: (typeof totals)[number]) =>
    t.before != null && t.after != null && Number(t.before) === Number(t.after);
  const moved = totals.filter((t) => !same(t));
  const still: { word: string; value?: string | null }[] = totals
    .filter(same)
    .map((t) => ({ word: t.word, value: Number(t.after) === 0 ? null : t.after }));
  if (impact.holdings_affected === 0) still.unshift({ word: "holdings" });
  const one = still.length === 1 && !["holdings", "realized gains"].includes(still[0].word);
  return (
    <div className="space-y-3">
      {impact.holdings_affected > 0 && !accounts?.length && (
        <p className="text-sm">
          Changes {impact.holdings_affected} holding{impact.holdings_affected === 1 ? "" : "s"}.
        </p>
      )}
      {moved.length > 0 && (
        <dl className="flex flex-wrap gap-x-10 gap-y-3">
          {moved.map(({ label, word, ...figures }) => (
            <div key={word}>
              <dt className="text-xs text-ink-muted">{label}</dt>
              <dd className="text-md tabular-nums">
                <BeforeAfter money privacy={privacy} {...figures} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {still.length > 0 && (
        <p className="text-sm text-ink-muted">
          {still.map(({ word, value }, i) => (
            <React.Fragment key={word}>
              {i > 0 && (i === still.length - 1 ? " and " : ", ")}
              {i === 0 ? word.charAt(0).toUpperCase() + word.slice(1) : word}
              {value && (
                <>
                  {" "}
                  (<Money value={value} privacy={privacy} />)
                </>
              )}
            </React.Fragment>
          ))}{" "}
          {one ? "stays" : "stay"} the same.
        </p>
      )}
      {impact.has_incomplete_gains && (
        <p className="text-sm text-warning">
          Some disposals in affected FYs are incomplete (missing cost, purchase date, or unmatched
          units), so realized gain and tax totals are partial estimates.
        </p>
      )}
    </div>
  );
};
