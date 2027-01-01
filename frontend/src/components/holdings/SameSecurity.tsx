import { Layers } from "../ui/icons";
import React, { useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { Button, Callout, Field, NativeSelect } from "../ui";

type HoldingDetailResponse = components["schemas"]["HoldingDetailResponse"];

interface SameSecurityProps {
  detail: HoldingDetailResponse;
  /** Show the queued link in the Inbox, where it is checked and approved. */
  onReview: (reviewItemId: number) => void;
  /** Reload holdings after a link is undone. */
  onChanged: () => Promise<void>;
}

/** Link a holding saved without an ISIN to the same security saved with one, or undo a link. */
export const SameSecurity: React.FC<SameSecurityProps> = ({ detail, onReview, onChanged }) => {
  const options = detail.same_security_options ?? [];
  const links = detail.same_security_links ?? [];
  const [choosing, setChoosing] = useState(false);
  const [isin, setIsin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (options.length === 0 && links.length === 0) return null;

  const run = async (request: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await request();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The server did not answer.");
    } finally {
      setBusy(false);
    }
  };

  const propose = () =>
    run(async () => {
      const { review_item_id } = await apiJson<
        components["schemas"]["SameSecurityProposalResponse"]
      >(`/api/holdings/${detail.holding.instrument_id}/same-security`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ same_as_isin: isin }),
      });
      onReview(review_item_id);
    });

  const undo = (linkId: number) =>
    run(async () => {
      await apiJson(`/api/same-security-links/${linkId}`, { method: "DELETE" });
      await onChanged();
    });

  return (
    <section className="space-y-2" aria-label="Same security">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold text-base">Same security</h3>
        {options.length > 0 && !choosing && (
          <Button
            variant="ghost"
            size="sm"
            icon={<Layers aria-hidden />}
            onClick={() => setChoosing(true)}
          >
            Link to a holding with an ISIN
          </Button>
        )}
      </div>

      {options.length > 0 && !choosing && (
        <p className="text-sm text-ink-muted">
          {options.some((option) => option.symbol_matches)
            ? "This holding has no ISIN, and another holding has the same symbol. If they are one security, link them to show it once."
            : "This holding has no ISIN. If a statement added it a second time with one, link the two to show it once."}
        </p>
      )}

      {choosing && options.length > 0 && (
        <form
          className="p-2.5 rounded-box border border-rule bg-surface space-y-2 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            void propose();
          }}
        >
          <Field
            label="Same security as"
            description="You check the units and cost before and after in the Inbox. Nothing changes until you approve it there."
          >
            <NativeSelect size="sm" required value={isin} onChange={(e) => setIsin(e.target.value)}>
              <option value="">Choose a holding</option>
              {[true, false].map((matches) => {
                const group = options.filter((option) => option.symbol_matches === matches);
                return (
                  group.length > 0 && (
                    <optgroup
                      key={String(matches)}
                      label={matches ? "Same symbol" : "Can't be matched by symbol"}
                    >
                      {group.map((option) => (
                        <option key={option.isin} value={option.isin}>
                          {option.name} ({option.isin})
                        </option>
                      ))}
                    </optgroup>
                  )
                );
              })}
            </NativeSelect>
          </Field>
          <div className="flex items-center gap-2">
            <Button type="submit" variant="primary" size="sm" disabled={busy || !isin}>
              {busy ? "Checking…" : "Review in Inbox"}
            </Button>
            <Button
              size="sm"
              disabled={busy}
              onClick={() => {
                setChoosing(false);
                setError(null);
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      )}

      {links.map((link) => (
        <div
          key={link.link_id}
          className="flex items-center justify-between gap-2 p-2.5 rounded-box border border-rule bg-surface text-sm"
        >
          <span className="min-w-0 wrap-anywhere">
            Includes <span className="font-semibold">{link.name}</span>, saved without an ISIN
          </span>
          <Button
            size="sm"
            disabled={busy}
            aria-label={`Undo the link to ${link.name}`}
            onClick={() => void undo(link.link_id)}
          >
            Undo link
          </Button>
        </div>
      ))}

      {error && <Callout tone="error">{error}</Callout>}
    </section>
  );
};
