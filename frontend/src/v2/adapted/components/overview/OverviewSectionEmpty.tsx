import React from "react";
import type { components } from "../../../../api/schema";
import { FilesLink } from "../../../components/FilesLink";
import { Badge, Card } from "../../../../components/ui";

type OverviewResponse = components["schemas"]["OverviewResponse"];

interface SectionEmptyCopy {
  title: string;
  body: string;
  note?: string;
  /** Added by hand first, not from a file. */
  byHand?: true;
}

const SECTION_COPY: Record<string, SectionEmptyCopy> = {
  mutual_funds: {
    title: "No mutual funds in this view yet",
    body: "Import a detailed CAMS, KFintech or MFCentral CAS PDF (or a Kuvera CSV) in Import & export to fill this view with full purchase dates and cost.",
    note: "You can also add a holding manually — choose Mutual Fund as the asset kind.",
  },
  stocks: {
    title: "No stocks in this view yet",
    body: "Import a broker tradebook or order history (Zerodha, Groww, Upstox, Kotak Neo, E*TRADE, Charles Schwab, or any broker CSV/Excel) in Import & export.",
    note: "You can also add a stock manually, and drop an NSDL or CDSL demat CAS later to reconcile closing balances.",
  },
  etfs: {
    title: "No ETFs in this view yet",
    body: "Import a broker tradebook or order history (Zerodha, Groww, Upstox, or any broker CSV/Excel) in Import & export.",
    note: "You can also add an ETF manually (choose ETF as the asset kind), and drop an NSDL or CDSL demat CAS later to reconcile closing balances.",
  },
  rsus: {
    title: "No RSUs in this view yet",
    body: "Import your employer's E*TRADE or Charles Schwab files in Import & export, or add a stock manually with the event type RSU vest.",
    note: "Only shares that have vested count. They also stay under India stocks or US stocks.",
  },
  esops: {
    title: "No ESOPs in this view yet",
    body: "Add one manually: choose ESOP as the asset kind, then enter what you paid and what it is worth today.",
    note: "Leave out options that haven't vested.",
    byHand: true,
  },
  epf: {
    title: "No EPF in this view yet",
    body: "Add your EPF account manually: choose EPF as the asset kind, then enter its balance and contributions.",
    byHand: true,
  },
  ppf: {
    title: "No PPF in this view yet",
    body: "Add your PPF account manually: choose PPF as the asset kind, then enter its balance and contributions.",
    byHand: true,
  },
  pms: {
    title: "No PMS in this view yet",
    body: "Add one manually: choose PMS as the asset kind, then enter what you paid in and what it is worth today.",
    note: "For one you already added as a custom asset, open it in Holdings and choose PMS as its asset type.",
    byHand: true,
  },
  property: {
    title: "No property in this view yet",
    body: "Add one manually: choose Property as the asset kind, then enter what you paid and what it is worth today.",
    byHand: true,
  },
  nps: {
    title: "No NPS holdings in this view yet",
    body: "Use Add or manage NPS in Import & export to record your NPS account and contributions, or bulk-import them with the Chavanni CSV template.",
    byHand: true,
  },
  fixed_gold: {
    title: "No fixed-income or gold holdings in this view yet",
    body: "Add an FD, EPF, PPF, SGB or custom asset (such as a bond) manually (pick its asset kind in the form), or bulk-import rows with the Chavanni CSV template.",
    byHand: true,
  },
};

const DEFAULT_COPY: SectionEmptyCopy = {
  title: "No holdings in this view yet",
  body: "Import a statement in Import & export or add a holding manually to populate this view.",
};

export const OverviewSectionEmpty: React.FC<{
  data: OverviewResponse;
  bucket: string;
  /** "h2" on a page that has its own title. */
  heading?: "h1" | "h2";
}> = ({ data, bucket, heading: Heading = "h1" }) => {
  const copy = SECTION_COPY[bucket] ?? DEFAULT_COPY;

  return (
    <Card className="p-6 sm:p-8 space-y-4 max-w-3xl">
      <div className="space-y-2.5">
        <Badge tone="accent" caps>
          {data.scope_label}
        </Badge>
        <Heading className="font-serif-display text-2xl sm:text-3xl leading-tight text-ink">
          {copy.title}
        </Heading>
        <p className="text-base text-ink-muted leading-relaxed">{copy.body}</p>
        {copy.note && (
          <p className="text-sm text-ink-muted leading-relaxed">{copy.note}</p>
        )}
      </div>

      <FilesLink tab={copy.byHand ? "add" : "import"} />
    </Card>
  );
};
