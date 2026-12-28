import { ArrowUpRight, FileText, Plus } from "../ui/icons";
import React from "react";
import type { components } from "../../api/schema";
import type { OverviewNavigate } from "../../lib/overview";
import { Badge, Button, Card } from "../ui";

type OverviewResponse = components["schemas"]["OverviewResponse"];

interface SectionEmptyCopy {
  title: string;
  body: string;
  note?: string;
  actionOrder: "import-first" | "manual-first" | "nps";
}

const SECTION_COPY: Record<string, SectionEmptyCopy> = {
  mutual_funds: {
    title: "No mutual funds in this view yet",
    body: "Import a detailed CAMS, KFintech or MFCentral CAS PDF (or a Kuvera CSV) in Inbox to fill this view with full purchase dates and cost.",
    note: "You can also add a holding manually — choose Mutual Fund as the asset kind.",
    actionOrder: "import-first",
  },
  stocks: {
    title: "No stocks in this view yet",
    body: "Import a broker tradebook or order history (Zerodha, Groww, Upstox, Kotak Neo, E*TRADE, Charles Schwab, or any broker CSV/Excel) in Inbox.",
    note: "You can also add a stock manually, and drop an NSDL or CDSL demat CAS later to reconcile closing balances.",
    actionOrder: "import-first",
  },
  etfs: {
    title: "No ETFs in this view yet",
    body: "Import a broker tradebook or order history (Zerodha, Groww, Upstox, or any broker CSV/Excel) in Inbox.",
    note: "You can also add an ETF manually (choose ETF as the asset kind), and drop an NSDL or CDSL demat CAS later to reconcile closing balances.",
    actionOrder: "import-first",
  },
  rsus: {
    title: "No RSUs in this view yet",
    body: "Import your employer's E*TRADE or Charles Schwab files in Inbox, or add a stock manually with the event type RSU vest.",
    note: "Only shares that have vested count. They also stay under India stocks or US stocks.",
    actionOrder: "import-first",
  },
  esops: {
    title: "No ESOPs in this view yet",
    body: "Add one manually: choose ESOP as the asset kind, then enter what you paid and what it is worth today.",
    note: "Leave out options that haven't vested.",
    actionOrder: "manual-first",
  },
  epf: {
    title: "No EPF in this view yet",
    body: "Add your EPF account manually: choose EPF as the asset kind, then enter its balance and contributions.",
    actionOrder: "manual-first",
  },
  ppf: {
    title: "No PPF in this view yet",
    body: "Add your PPF account manually: choose PPF as the asset kind, then enter its balance and contributions.",
    actionOrder: "manual-first",
  },
  property: {
    title: "No property in this view yet",
    body: "Add one manually: choose Property as the asset kind, then enter what you paid and what it is worth today.",
    actionOrder: "manual-first",
  },
  nps: {
    title: "No NPS holdings in this view yet",
    body: "Open Holdings and use Add or manage NPS to record your NPS account and contributions, or bulk-import them with the Chavanni CSV template in Inbox.",
    actionOrder: "nps",
  },
  fixed_gold: {
    title: "No fixed-income or gold holdings in this view yet",
    body: "Add an FD, EPF, PPF, SGB or custom asset (such as a bond) manually (pick its asset kind in the form), or bulk-import rows with the Chavanni CSV template in Inbox.",
    actionOrder: "manual-first",
  },
};

const DEFAULT_COPY: SectionEmptyCopy = {
  title: "No holdings in this view yet",
  body: "Import a statement in Inbox or add a holding manually to populate this view.",
  actionOrder: "import-first",
};

export const OverviewSectionEmpty: React.FC<{
  data: OverviewResponse;
  bucket: string;
  onNavigate: OverviewNavigate;
  onOpenManual: () => void;
}> = ({ data, bucket, onNavigate, onOpenManual }) => {
  const copy = SECTION_COPY[bucket] ?? DEFAULT_COPY;

  return (
    <Card className="p-6 sm:p-8 space-y-4 max-w-3xl">
      <div className="space-y-2.5">
        <Badge tone="accent" caps>
          {data.scope_label}
        </Badge>
        <h1 className="font-serif-display text-2xl sm:text-3xl leading-tight text-ink">
          {copy.title}
        </h1>
        <p className="text-base text-ink-muted leading-relaxed">{copy.body}</p>
        {copy.note && (
          <p className="text-sm text-ink-muted leading-relaxed">{copy.note}</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 pt-1">
        {copy.actionOrder === "nps" ? (
          <>
            <Button
              variant="primary"
              size="lg"
              icon={<Plus />}
              iconEnd={<ArrowUpRight />}
              onClick={() => onNavigate("holdings")}
            >
              <span>Open NPS in Holdings</span>
            </Button>
            <Button
              size="lg"
              icon={<FileText />}
              iconEnd={<ArrowUpRight />}
              onClick={() => onNavigate("inbox", { inboxTab: "upload" })}
            >
              <span>Import CSV in Inbox</span>
            </Button>
          </>
        ) : copy.actionOrder === "manual-first" ? (
          <>
            <Button variant="primary" size="lg" icon={<Plus />} onClick={onOpenManual}>
              <span>Add a holding manually</span>
            </Button>
            <Button
              size="lg"
              icon={<FileText />}
              iconEnd={<ArrowUpRight />}
              onClick={() => onNavigate("inbox", { inboxTab: "upload" })}
            >
              <span>Import statements</span>
            </Button>
          </>
        ) : (
          <>
            <Button
              variant="primary"
              size="lg"
              icon={<FileText />}
              iconEnd={<ArrowUpRight />}
              onClick={() => onNavigate("inbox", { inboxTab: "upload" })}
            >
              <span>Import statements</span>
            </Button>
            <Button size="lg" icon={<Plus />} onClick={onOpenManual}>
              <span>Add a holding manually</span>
            </Button>
          </>
        )}
      </div>
    </Card>
  );
};
