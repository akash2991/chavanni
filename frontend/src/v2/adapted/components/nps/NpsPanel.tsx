import { ChevronDown, ChevronUp } from "../../../../components/ui/icons";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiJson } from "../../../../lib/api";
import { Badge, Button, Callout, Card, Tabs } from "../../../../components/ui";
import { NpsAccountForm } from "../../../../components/nps/NpsAccountForm";
import { NpsChargeForm } from "../../../../components/nps/NpsChargeForm";
import { NpsContributionForm } from "../../../../components/nps/NpsContributionForm";
import { NpsNavForm } from "../../../../components/nps/NpsNavForm";
import { NpsSchemeChangeForm } from "../../../../components/nps/NpsSchemeChangeForm";
import { NpsFeedSwitch, NpsSummary } from "./NpsSummary";
import type { MetaResponse, NpsSummaryResponse } from "../../../../components/nps/npsShared";

interface NpsPanelProps {
  /** `figures` on Holdings; `entry` where things are added. */
  part: "figures" | "entry";
  privacy: boolean;
  selectedPan?: string;
  onChanged?: () => Promise<void> | void;
}

type FormTab = "account" | "contribution" | "change" | "charge" | "nav";

const NpsPanel: React.FC<NpsPanelProps> = ({ part, privacy, selectedPan, onChanged }) => {
  const [open, setOpen] = useState(false);
  const [formTab, setFormTab] = useState<FormTab>("account");
  const [meta, setMeta] = useState<MetaResponse | null>(null);
  const [summary, setSummary] = useState<{ pan: string; data: NpsSummaryResponse } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [feedBusy, setFeedBusy] = useState(false);
  const requestSeq = useRef(0);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      const seq = ++requestSeq.current;
      const pan = selectedPan ?? "";
      try {
        const qs = pan ? `?pan_id=${encodeURIComponent(pan)}` : "";
        const [m, s] = await Promise.all([
          apiJson<MetaResponse>("/api/meta", signal ? { signal } : undefined),
          apiJson<NpsSummaryResponse>(`/api/nps/summary${qs}`, signal ? { signal } : undefined),
        ]);
        if (signal?.aborted || seq !== requestSeq.current) return;
        setMeta(m);
        setSummary({ pan, data: s });
        setLoadError(null);
      } catch (err) {
        if (signal?.aborted || seq !== requestSeq.current) return;
        if ((err as { name?: string } | null)?.name === "AbortError") return;
        setLoadError(err instanceof Error ? err.message : "The server did not answer.");
      }
    },
    [selectedPan]
  );

  useEffect(() => {
    const controller = new AbortController();
    setError(null);
    setLoadError(null);
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const pans = meta?.pans ?? [];
  const currentSummary =
    summary && summary.pan === (selectedPan ?? "") ? summary.data : null;
  const accounts = currentSummary?.accounts ?? [];
  const holdings = currentSummary?.holdings ?? [];
  const events = currentSummary?.events ?? [];
  const fallbackPan = useCallback(
    (m: MetaResponse | null) => {
      if (!m) return "";
      const selected = selectedPan
        ? m.pans.find((p) => p.pan_id === selectedPan)
        : m.pans.find((p) => p.is_primary) || m.pans[0];
      return selected?.pan || "";
    },
    [selectedPan]
  );

  const retry = async () => {
    setRetrying(true);
    await load();
    setRetrying(false);
  };
  const refresh = async () => {
    await onChanged?.();
    await load();
  };
  const onSaved = async (message: string) => {
    setError(null);
    setNotice(message);
    await refresh();
  };
  const onError = (message: string) => {
    setNotice(null);
    setError(message);
  };

  const toggleFeed = async (next: boolean) => {
    setFeedBusy(true);
    try {
      await apiJson("/api/nps/nav-feed", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: next }),
      });
      setError(null);
      setNotice(
        next
          ? "Automatic NPS NAV download is on. Chavanni will fetch the public daily file from Protean eGov."
          : "Automatic NPS NAV download is off."
      );
      await refresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Could not change the NPS NAV feed");
    } finally {
      setFeedBusy(false);
    }
  };

  const messages = (
    <>
      {error && <Callout tone="error">{error}</Callout>}
      {notice && <Callout tone="success">{notice}</Callout>}
    </>
  );

  // Without NPS, Holdings has nothing to show; it is added on Import & export.
  if (part === "figures" && !loadError && accounts.length + holdings.length + events.length === 0) {
    return null;
  }

  return (
    <Card as="section" className="p-3.5 sm:p-4 space-y-3" aria-label="NPS holdings">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-md font-semibold flex items-center gap-2">
            NPS (National Pension System)
            {currentSummary && (
              <Badge>
                {holdings.length} scheme{holdings.length === 1 ? "" : "s"}
              </Badge>
            )}
          </h2>
        </div>
        {part === "entry" && <Button
          variant="ghost"
          size="sm"
          icon={open ? <ChevronUp /> : <ChevronDown />}
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
        >
          Add or manage NPS
        </Button>}
      </div>

      {loadError && (
        <Callout
          tone="error"
          title="NPS holdings couldn't be loaded"
          action={
            <Button size="sm" onClick={() => void retry()} loading={retrying}>
              Try again
            </Button>
          }
        >
          {loadError}
        </Callout>
      )}
      {!open && messages}

      {part === "entry" && summary && (
        <NpsFeedSwitch
          feedEnabled={summary.data.nav_feed_enabled}
          feedBusy={feedBusy}
          onToggleFeed={toggleFeed}
        />
      )}
      {part === "figures" && summary && (
        <NpsSummary
          accounts={accounts}
          holdings={holdings}
          events={events}
          privacy={privacy}
          taxNote={summary.data.tax_note}
        />
      )}

      {open && (
        <div className="space-y-3 border-t border-rule pt-3">
          <Tabs
            label="NPS forms"
            value={formTab}
            onValueChange={setFormTab}
            items={[
              { value: "account", label: "Add account" },
              { value: "contribution", label: "Contribution" },
              { value: "change", label: "Scheme change" },
              { value: "charge", label: "Charge" },
              { value: "nav", label: "Enter NAV" },
            ]}
          />
          {messages}
          {formTab === "account" && (
            <NpsAccountForm
              key={fallbackPan(meta)}
              pans={pans}
              initialPan={fallbackPan(meta)}
              onSaved={onSaved}
              onError={onError}
            />
          )}
          {formTab === "contribution" && (
            <NpsContributionForm accounts={accounts} onSaved={onSaved} onError={onError} />
          )}
          {formTab === "change" && (
            <NpsSchemeChangeForm
              accounts={accounts}
              holdings={holdings}
              onSaved={onSaved}
              onError={onError}
            />
          )}
          {formTab === "charge" && (
            <NpsChargeForm
              accounts={accounts}
              holdings={holdings}
              onSaved={onSaved}
              onError={onError}
            />
          )}
          {formTab === "nav" && (
            <NpsNavForm holdings={holdings} onSaved={onSaved} onError={onError} />
          )}
        </div>
      )}
    </Card>
  );
};

export default NpsPanel;
