import React, { useState } from "react";
import { Button, Callout, Field, Input } from "../../../components/ui";
import { errorText } from "../bank/bankShared";
import type { Loans } from "./loanText";

/** What was typed as a number, without the marks people add to it. */
export const typedNumber = (text: string) => text.replace(/[,\s₹%]/g, "");

export function useSaving(onSaved: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async (send: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await send();
      onSaved();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, save };
}

export type Shares = Record<string, string>;

export const sharesOf = (people: { pan_id: string; share: string }[]): Shares =>
  Object.fromEntries(people.map((p) => [p.pan_id, p.share]));

export const givenShares = (shares: Shares) =>
  Object.entries(shares)
    .map(([pan_id, share]) => ({ pan_id, share: typedNumber(share) }))
    .filter((s) => Number(s.share) !== 0);

/** Each person's part in percent, and a reminder while the parts don't make a whole. */
export const ShareFields: React.FC<{
  legend: string;
  people: Loans["people"];
  shares: Shares;
  onChange: (shares: Shares) => void;
}> = ({ legend, people, shares, onChange }) => {
  const total = givenShares(shares).reduce((sum, s) => sum + Number(s.share), 0);
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">{legend}</legend>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {people.map((p) => (
          <Field key={p.pan_id} label={p.label}>
            <Input
              inputMode="decimal"
              placeholder="0"
              value={shares[p.pan_id] ?? ""}
              onChange={(e) => onChange({ ...shares, [p.pan_id]: e.target.value })}
            />
          </Field>
        ))}
      </div>
      <p role="status" className="text-sm text-warning">
        {/* NaN, from something that isn't a number, isn't 100 either. */}
        {Math.abs(total - 100) <= 0.00001 ? "" : "The shares must add up to 100%."}
      </p>
    </fieldset>
  );
};

export const FormEnd: React.FC<{
  error: string;
  busy: boolean;
  onClose: () => void;
  children?: React.ReactNode;
}> = ({ error, busy, onClose, children }) => (
  <>
    {error && <Callout tone="error">{error}</Callout>}
    <div className="flex flex-wrap justify-end gap-2">
      {children}
      <Button disabled={busy} onClick={onClose}>Cancel</Button>
      <Button type="submit" variant="primary" loading={busy}>Save</Button>
    </div>
  </>
);
