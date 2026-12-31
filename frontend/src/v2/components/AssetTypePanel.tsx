import React, { useState } from "react";
import type { components } from "../../api/schema";
import { Button, Callout, Card, Field, Input, Select } from "../../components/ui";
import { apiJson } from "../../lib/api";
import { useLoaded } from "../hooks/useLoaded";
import { ASSET_TYPES, PMS_CONTENTS } from "../lib/assetTypes";
import { LoadError } from "./LoadError";

type Saved = components["schemas"]["AssetTypeDto"];
const PLAIN = "custom";

/** What a custom asset is, such as a PMS, and who runs it, or that a deposit is really a property. It moves the holding to that asset filter. */
export const AssetTypePanel: React.FC<{
  instrumentId: number;
  deposit?: boolean;
  onEnterValue: () => void;
  /** Reloads every figure. */
  onChanged: () => Promise<void>;
}> = ({ instrumentId, deposit = false, onEnterValue, onChanged }) => {
  const url = `/api/instruments/${instrumentId}/asset-type`;
  const [version, setVersion] = useState(0);
  const { data, failed, retry } = useLoaded<Saved>(url, version);
  const [draft, setDraft] = useState<{ type: string; manager: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (failed) return <LoadError title="The asset type couldn't be loaded" message={failed} onRetry={retry} />;
  if (!data) return null;
  const isPms = data.asset_type === "pms";
  const shown = draft ?? { type: data.asset_type ?? PLAIN, manager: data.manager ?? "" };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiJson<Saved>(url, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          asset_type: shown.type === PLAIN ? null : shown.type,
          manager: shown.type === "pms" ? shown.manager : null,
        }),
      });
      setDraft(null);
      setVersion((n) => n + 1);
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't be saved.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card as="section" aria-label="Asset type" className="space-y-2 p-3 text-sm">
      {isPms && (
        <>
          <p>
            <span className="text-ink-muted">Portfolio manager:</span> {data.manager ?? "—"}
          </p>
          <p className="text-ink-muted">
            {PMS_CONTENTS} There is no price feed: the value is the last one you entered.
          </p>
        </>
      )}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Field label="Asset type">
          <Select
            label="Asset type"
            value={shown.type}
            disabled={busy}
            onValueChange={(type) => setDraft({ ...shown, type })}
            options={[
              { value: PLAIN, label: deposit ? "Fixed deposit" : "Other custom asset" },
              ...ASSET_TYPES.filter((t) => !deposit || t.id === "property").map((t) => ({ value: t.id, label: t.label })),
            ]}
          />
        </Field>
        {shown.type === "pms" && (
          <Field label="Portfolio manager (optional)">
            <Input
              maxLength={80}
              value={shown.manager}
              disabled={busy}
              onChange={(e) => setDraft({ ...shown, manager: e.target.value })}
            />
          </Field>
        )}
      </div>
      {error && <Callout tone="error">{error}</Callout>}
      <div className="flex flex-wrap gap-2">
        {draft && (
          <Button variant="primary" size="sm" disabled={busy} onClick={() => void save()}>
            Save asset type
          </Button>
        )}
        {!deposit && (
          <Button size="sm" onClick={onEnterValue}>
            Enter a new value
          </Button>
        )}
      </div>
    </Card>
  );
};
