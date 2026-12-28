import React, { useState } from "react";
import type { BankScopeState } from "../../hooks/useBankScope";
import { Button, Callout } from "../../../components/ui";
import { errorText, postJson } from "./bankShared";

/** On the bank pages: add a HUF's PAN, say which HUF a PAN is, or undo that. */
export const HufPanNote: React.FC<{
  scope: BankScopeState;
  onAddPan: (label: string) => void;
  onLinked: (panId: string) => void;
}> = ({ scope, onAddPan, onLinked }) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!scope.extraOwners) return null;
  const save = async (url: string, body: object, panId: string) => {
    setBusy(true);
    setError(null);
    try {
      await postJson(url, body);
      onLinked(panId);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  const chosen = scope.others.find((o) => o.id === scope.owner && o.is_huf);
  const linked = scope.linked.find((l) => l.pan_id === scope.owner);
  const offers = scope.others.flatMap((huf) => huf.matches.map((pan) => ({ huf, pan })));
  return (
    <>
      {error && (
        <Callout tone="error" className="mb-4">
          {error}
        </Callout>
      )}
      {offers.map(({ huf, pan }) => (
        <Callout key={`${huf.id}-${pan.pan_id}`} tone="info" className="mb-4">
          Is the PAN you added as {pan.label} that of {huf.label}, whose bank accounts are here? Its accounts,
          categories and links then move to that PAN. No amount changes, and you can undo it.{" "}
          <Button
            size="sm"
            disabled={busy}
            onClick={() => void save("/api/bank/huf-links", { huf_id: huf.id, pan_id: pan.pan_id }, pan.pan_id)}
          >
            Yes, link {huf.label}
          </Button>
        </Callout>
      ))}
      {chosen && chosen.matches.length === 0 && (
        <Callout tone="info" className="mb-4">
          {chosen.label} has bank accounts here, but its PAN isn&apos;t added.{" "}
          <Button size="sm" onClick={() => onAddPan(chosen.label)}>
            Add PAN
          </Button>
        </Callout>
      )}
      {linked && (
        <p className="mb-4 text-sm text-ink-muted">
          Linked to the bank accounts of {linked.label}.{" "}
          <Button
            variant="link"
            size="sm"
            disabled={busy}
            onClick={() => void save("/api/bank/huf-links/undo", { pan_id: linked.pan_id }, "")}
          >
            Undo
          </Button>
        </p>
      )}
    </>
  );
};
