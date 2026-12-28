import React from "react";
import { Badge } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { Rupees } from "../bank/bankShared";
import { count, HIDDEN } from "../bank/bankText";
import { Fact } from "../FigureCard";
import { per, type Every } from "../recurring/recurringText";
import { OriginalFileButton } from "../sources/OriginalFile";
import type { Paper } from "./insuranceText";

type Point = Paper["facts"][number] | NonNullable<Paper["review"]>["watch"][number];

const SOURCE: Record<Paper["source"], string> = {
  policy: "",
  proposal: "From a proposal, not the policy",
  wording: "From the general wording: it doesn't say who is covered or for how much",
  notes: "From your own notes, not the policy",
};

const FACTS: Record<string, string> = {
  sum_insured: "Sum insured", death_cover: "Paid on death", maturity_sum: "Paid at maturity", bonus: "Bonus so far",
  maturity_date: "Matures", renewal_date: "Renewal due", covered: "Who is covered", waiting_period: "Waiting periods",
  room_rent: "Room rent", co_pay: "Your share of a claim", deductible: "You pay first", no_claim_bonus: "No-claim bonus",
  nominee: "Nominee", add_ons: "Add-ons", claim_rules: "Making a claim", note: "Also",
};

const FILE_KINDS: Record<Paper["files"][number]["kind"], string> = {
  schedule: "Schedule", terms: "Terms and conditions", renewal: "Renewal notice", receipt: "Receipt", proposal: "Proposal", other: "Other",
};

/** A day with its year, always: a cover often runs from one year into the next. */
const withYear = (day: string | null) => (day ? formatDayMonth(day, new Date(0)) : "—");

/** Opens the document something is written in, at its page. */
const Place: React.FC<{ of: Pick<Point, "file_id" | "page"> }> = ({ of }) =>
  of.file_id === null ? null : <OriginalFileButton fileId={of.file_id} page={of.page ?? undefined} />;

const Points: React.FC<{ title: string; points: Point[]; privacy: boolean }> = ({ title, points, privacy }) =>
  points.length === 0 ? null : (
    <div className="space-y-1">
      <h3 className="font-semibold">{title}</h3>
      <ul className="list-disc space-y-1 pl-4">
        {points.map((p, i) => <li key={i} className="break-words [overflow-wrap:anywhere]">{privacy ? HIDDEN : p.text} <Place of={p} /></li>)}
      </ul>
    </div>
  );

/** What stands out before the card is opened. */
export const PaperMarks: React.FC<{ paper: Paper }> = ({ paper: p }) => {
  const watch = p.review?.watch.length ?? 0;
  const matures = p.facts.find((f) => f.key === "maturity_date")?.text;
  return (
    <>
      {p.finished === "matured" && matures && <p className="text-sm">Matured {withYear(matures)}.</p>}
      {p.finished === "all_paid" && <p className="text-sm">All premiums paid.</p>}
      {p.cover_ended && (
        <p className="text-sm">Cover ended {withYear(p.cover_ended)}{!p.later_policy && ", no later policy found here"}.</p>
      )}
      {p.source !== "policy" && <p className="text-sm text-ink-muted">{SOURCE[p.source]}.</p>}
      {watch > 0 && <p><Badge tone="warning">{count(watch, "point")} to watch</Badge></p>}
    </>
  );
};

/** The policy's money: premiums by its papers, those the bank shows, and what came back. */
export const PaperMoney: React.FC<{ paper: Paper; privacy: boolean }> = ({ paper: p, privacy }) => {
  if (p.due_count === 0 && p.received === null && !p.matured) return null;
  return (
    <div className="space-y-1 text-sm">
      <dl className="grid grid-cols-2 gap-2">
        {p.due_count > 0 && (
          <Fact name={`${count(p.due_count, "premium")} due by the papers`}><Rupees value={p.due_total} privacy={privacy} /></Fact>
        )}
        <Fact name={`${count(p.seen_count, "premium")} seen in the bank`}><Rupees value={p.seen_count ? p.seen_total : null} privacy={privacy} /></Fact>
        {(p.matured || p.received !== null) && <Fact name="Received"><Rupees value={p.received} privacy={privacy} /></Fact>}
        {p.matured && <Fact name="Received less premiums"><Rupees value={p.gain} privacy={privacy} /></Fact>}
      </dl>
      {p.matured && p.received === null && <p className="text-ink-muted">Matured, but no payment from the insurer is linked to it.</p>}
      {p.matured && p.due_count === 0 && <p className="text-ink-muted">Its premiums aren&apos;t known.</p>}
      {p.missing_years.length > 0 && <p className="text-ink-muted">Not known: the premium of {p.missing_years.join(", ")}.</p>}
    </div>
  );
};

/** Everything the papers say, each with the document and page it is from. */
export const PaperDetails: React.FC<{ paper: Paper; privacy: boolean }> = ({ paper: p, privacy }) => (
  <div className="space-y-3 border-t border-rule pt-2 text-sm">
    {p.premium && (
      <p>
        Premium by the papers: <Rupees value={p.premium.amount} privacy={privacy} />{" "}
        {p.premium.every === "once" ? "once" : per(p.premium.every as Every)}
        {p.premium.first_due && `, from ${formatDayMonth(p.premium.first_due)}`}
        {p.premium.last_due && `, last due ${formatDayMonth(p.premium.last_due)}`}.
      </p>
    )}
    {p.covers.length > 0 && (
      <div className="space-y-1">
        <h3 className="font-semibold">Cover</h3>
        <ul className="space-y-1">
          {p.covers.map((c) => (
            <li key={`${c.name}-${c.start}`}>
              {c.name}: {withYear(c.start)} to {withYear(c.end)}
              {c.sum_insured && <>, <Rupees value={c.sum_insured} privacy={privacy} whole /></>} <Place of={c} />
            </li>
          ))}
        </ul>
      </div>
    )}
    {p.facts.length > 0 && (
      <dl className="space-y-2">
        {p.facts.map((f, i) => (
          <Fact key={i} name={FACTS[f.key] ?? f.key}>
            <span className="break-words font-normal [overflow-wrap:anywhere]">
              {f.money ? <Rupees value={f.text} privacy={privacy} /> : f.key.endsWith("_date") ? formatDayMonth(f.text) : privacy ? HIDDEN : f.text}{" "}
              <Place of={f} />
            </span>
          </Fact>
        ))}
      </dl>
    )}
    {p.review && (
      <section aria-label={`Review: ${p.name}`} className="space-y-2 border-t border-rule pt-2">
        <p className="text-ink-muted">
          A reading of the papers by {privacy ? HIDDEN.toLowerCase() : p.review.by}, {formatDayMonth(p.review.date)}. Not professional advice.
        </p>
        <Points title="To watch" points={p.review.watch} privacy={privacy} />
        <Points title="What it covers" points={p.review.covers} privacy={privacy} />
        <Points title="Alternatives" points={p.review.alternatives} privacy={privacy} />
      </section>
    )}
    {p.files.length > 0 && (
      <div className="space-y-1">
        <h3 className="font-semibold">Documents</h3>
        <ul>
          {p.files.map((f) => (
            <li key={f.file_id} className="break-words [overflow-wrap:anywhere]">
              {FILE_KINDS[f.kind]}{!privacy && `: ${f.name}`} <OriginalFileButton fileId={f.file_id} />
            </li>
          ))}
        </ul>
      </div>
    )}
  </div>
);
