import React from "react";
import { Field, Input } from "../ui";

interface FaceValues {
  face_value_before?: string;
  face_value_after?: string;
}

/** A bond's face value per unit on either side of a principal repayment. */
export const FaceValueFields: React.FC<{
  values: FaceValues;
  onChange: (next: FaceValues) => void;
  size?: "sm";
}> = ({ values, onChange, size }) => (
  <div className="col-span-2 space-y-1.5">
    <div className="grid grid-cols-2 gap-2">
      <Field label="Face value before (₹)">
        <Input
          required
          size={size}
          inputMode="decimal"
          placeholder="1000"
          value={values.face_value_before ?? ""}
          onChange={(e) => onChange({ face_value_before: e.target.value })}
        />
      </Field>
      <Field label="Face value after (₹)">
        <Input
          required
          size={size}
          inputMode="decimal"
          placeholder="500"
          value={values.face_value_after ?? ""}
          onChange={(e) => onChange({ face_value_after: e.target.value })}
        />
      </Field>
    </div>
    <p className="text-xs text-ink-muted">
      Enter the face value of one unit. Your units stay the same and their cost falls in the same
      proportion. If the issuer took back some or all of your units, add a sale instead.
    </p>
  </div>
);
