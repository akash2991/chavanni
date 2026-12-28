import React from "react";
import { Field, Input } from "../../components/ui";
import { takesTds, TDS_HELP, TDS_LABEL } from "../lib/tds";

/** Tax held back from a deposit's payout, where the entry takes one. Upstream's own forms show it too. */
export const TdsField: React.FC<{
  kind: string | null | undefined;
  eventType: string;
  value: string | undefined;
  onChange: (value: string) => void;
  size?: "sm";
}> = ({ kind, eventType, value, onChange, size }) =>
  takesTds(kind, eventType) && (
    <Field label={TDS_LABEL} description={TDS_HELP}>
      <Input
        size={size}
        type="text"
        inputMode="decimal"
        placeholder="Optional"
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
      />
    </Field>
  );
