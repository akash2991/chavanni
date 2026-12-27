import React, { useState } from "react";
import { monthLabel } from "../../../components/bank/bankShared";
import { Button, Field, Input, Select } from "../../../components/ui";
import { todayIst } from "../../../lib/istDate";
import { monthOf } from "./bankText";

const CUSTOM = "custom";

/** The one control for the days a view is for. */
export const PeriodPicker: React.FC<{
  value: string;
  /** Financial years with transactions, newest first. */
  years: string[];
  onChange: (period: string) => void;
}> = ({ value, years, onChange }) => {
  const isCustom = value.includes("..");
  const [editing, setEditing] = useState(false);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const month = monthOf(value);
  const ready = from !== "" && to !== "" && from <= to;
  return (
    <div className="flex flex-wrap items-end gap-2">
      <Select
        label="Period"
        className="w-full sm:w-56"
        value={editing || isCustom ? CUSTOM : value}
        onValueChange={(next) => {
          setEditing(next === CUSTOM);
          if (next !== CUSTOM) onChange(next);
        }}
        options={[
          { value: "latest", label: "Latest full month" },
          { value: "this-month", label: "This month" },
          { value: "last-month", label: "Last month" },
          ...(month ? [{ value, label: monthLabel(month) }] : []),
          ...years.map((fy) => ({ value: `fy:${fy}`, label: `FY ${fy}` })),
          { value: "all", label: "Everything" },
          { value: CUSTOM, label: "Choose dates" },
        ]}
      />
      {(editing || isCustom) && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!ready) return;
            onChange(`${from}..${to}`);
            setEditing(false);
          }}
        >
          <Field label="From">
            <Input type="date" value={from} max={todayIst()} onChange={(e) => setFrom(e.target.value)} />
          </Field>
          <Field label="To">
            <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          </Field>
          <Button type="submit" disabled={!ready}>
            Show
          </Button>
        </form>
      )}
    </div>
  );
};
