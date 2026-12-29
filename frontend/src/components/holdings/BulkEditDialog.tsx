import React, { useEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { ApiError, apiJson, type Shortfall } from "../../lib/api";
import {
  MAX_BULK_EDIT_ROWS,
  buildBulkEditChanges,
  bulkDiffFieldLabel,
  computeBulkEditEligibility,
  feesLabelForCurrency,
  formatBulkDiffValue,
  hasIncompleteSetField,
  initialBulkEditDraft,
  partitionBulkEditRows,
  type BulkEditDraft,
  type BulkFieldMode,
} from "../../lib/bulkEdit";
import { eventTypeLabel } from "../../lib/labels";
import { makeSaveKey } from "../../lib/saveKey";
import { ShortfallNotice } from "../common/ShortfallNotice";
import { Money } from "../money/Money";
import { Badge, Button, Callout, Checkbox, Dialog, Field, Input, NativeSelect } from "../ui";

type RecentEventDto = components["schemas"]["RecentEventDto"];
type BulkEditEventsPreviewResponse = components["schemas"]["BulkEditEventsPreviewResponse"];
type BulkEditEventsResponse = components["schemas"]["BulkEditEventsResponse"];
type BulkEditExpectedDto = components["schemas"]["BulkEditExpectedDto"];
type ReviewChangeSetPreviewDto = components["schemas"]["ReviewChangeSetPreviewDto"];

export interface BulkEditAppliedInfo {
  message: string;
  undoToken: string | null;
}

export interface BulkEditDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selectedEvents: RecentEventDto[];
  allEvents: RecentEventDto[];
  privacy: boolean;
  onApplied: (result: BulkEditAppliedInfo) => Promise<void> | void;
}

const MODE_OPTIONS: Array<{ value: BulkFieldMode; label: string }> = [
  { value: "unchanged", label: "Leave unchanged" },
  { value: "set", label: "Set value" },
  { value: "clear", label: "Clear" },
];

const MONEY_DIFF_FIELDS = new Set([
  "fees",
  "amount",
  "price",
  "employee_amount",
  "employer_amount",
  "voluntary_amount",
  "taxable_corpus",
  "salary_tax_withheld",
  "employer_tax_inr_per_share",
]);

const INR_ONLY_MONEY_DIFF_FIELDS = new Set([
  "employee_amount",
  "employer_amount",
  "voluntary_amount",
  "taxable_corpus",
  "employer_tax_inr_per_share",
]);

export const BulkEditDialog: React.FC<BulkEditDialogProps> = ({
  open,
  onOpenChange,
  selectedEvents,
  allEvents,
  privacy,
  onApplied,
}) => {
  const [draft, setDraft] = useState<BulkEditDraft>(() => initialBulkEditDraft());
  const [excludedIds, setExcludedIds] = useState<Set<number>>(() => new Set());
  const [preview, setPreview] = useState<ReviewChangeSetPreviewDto | null>(null);
  const [expectedSnapshots, setExpectedSnapshots] = useState<Record<string, BulkEditExpectedDto>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [staleMsg, setStaleMsg] = useState<string | null>(null);
  const [applyShortfall, setApplyShortfall] = useState<{
    shortfalls: Shortfall[];
    message: string;
    signature: string;
  } | null>(null);
  const [saveKey, setSaveKey] = useState(() => makeSaveKey());
  const requestIdRef = useRef(0);

  const { editable, locked } = useMemo(
    () => partitionBulkEditRows(selectedEvents),
    [selectedEvents]
  );

  const tooManyRows = editable.length > MAX_BULK_EDIT_ROWS;

  const eventTypeOverride =
    draft.eventTypeMode === "set" && draft.eventType ? draft.eventType : undefined;

  const eligibility = useMemo(
    () => computeBulkEditEligibility(editable, allEvents, eventTypeOverride),
    [editable, allEvents, eventTypeOverride]
  );

  const changes = useMemo(
    () => buildBulkEditChanges(draft, eligibility),
    [draft, eligibility]
  );

  const incompleteSetField = hasIncompleteSetField(draft, eligibility);
  const hasChanges = Object.keys(changes).length > 0;
  const currencyById = useMemo(
    () => new Map(editable.map((ev) => [ev.id, ev.currency || "INR"])),
    [editable]
  );

  useEffect(() => {
    // Invalidate any in-flight preview or apply response when the dialog opens or closes.
    requestIdRef.current += 1;
    if (!open) return;
    setDraft(initialBulkEditDraft());
    setExcludedIds(new Set());
    setPreview(null);
    setExpectedSnapshots({});
    setBusy(false);
    setErr(null);
    setStaleMsg(null);
    setApplyShortfall(null);
    setSaveKey(makeSaveKey());
  }, [open]);

  function updateDraft(patch: Partial<BulkEditDraft>) {
    requestIdRef.current += 1;
    setDraft((prev) => ({ ...prev, ...patch }));
    setPreview(null);
    setExpectedSnapshots({});
    setErr(null);
    setStaleMsg(null);
    setApplyShortfall(null);
    setSaveKey(makeSaveKey());
  }

  async function runPreview(nextExcluded: Set<number>) {
    if (!hasChanges || incompleteSetField || editable.length === 0 || tooManyRows) return;
    const reqId = ++requestIdRef.current;
    setBusy(true);
    setErr(null);
    setStaleMsg(null);
    setApplyShortfall(null);
    try {
      const res = await apiJson<BulkEditEventsPreviewResponse>("/api/events/bulk-edit/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_ids: editable.map((ev) => ev.id),
          changes,
          excluded_event_ids: Array.from(nextExcluded),
        }),
      });
      if (reqId !== requestIdRef.current) return;
      setPreview(res.preview);
      setExpectedSnapshots(res.expected_snapshots);
      setSaveKey(makeSaveKey());
    } catch (e) {
      if (reqId !== requestIdRef.current) return;
      setPreview(null);
      setExpectedSnapshots({});
      setErr(e instanceof Error ? e.message : "Could not preview bulk edit.");
    } finally {
      if (reqId === requestIdRef.current) setBusy(false);
    }
  }

  async function runApply(confirmShortfall = false, shortfallsSignature?: string) {
    if (!preview || !hasChanges || incompleteSetField) return;
    const reqId = ++requestIdRef.current;
    setBusy(true);
    setErr(null);
    setStaleMsg(null);
    try {
      const res = await apiJson<BulkEditEventsResponse>("/api/events/bulk-edit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_ids: editable.map((ev) => ev.id),
          changes,
          expected_snapshots: expectedSnapshots,
          excluded_event_ids: Array.from(excludedIds),
          confirm_shortfall: confirmShortfall,
          ...(shortfallsSignature ? { shortfalls_signature: shortfallsSignature } : {}),
          save_key: saveKey,
        }),
      });
      if (reqId !== requestIdRef.current) return;
      setApplyShortfall(null);
      await onApplied({
        message: res.message,
        undoToken: res.undo_token ?? null,
      });
      onOpenChange(false);
    } catch (e) {
      if (reqId !== requestIdRef.current) return;
      if (e instanceof ApiError && e.status === 409) {
        if (e.shortfalls.length > 0) {
          const sig =
            e.detail &&
            typeof e.detail === "object" &&
            typeof (e.detail as { shortfalls_signature?: unknown }).shortfalls_signature === "string"
              ? (e.detail as { shortfalls_signature: string }).shortfalls_signature
              : preview.shortfalls_signature;
          setApplyShortfall({
            shortfalls: e.shortfalls,
            message: e.message,
            signature: sig,
          });
        } else {
          setStaleMsg(e.message);
        }
      } else {
        setErr(e instanceof Error ? e.message : "Failed to apply bulk edit.");
      }
    } finally {
      if (reqId === requestIdRef.current) setBusy(false);
    }
  }

  const canPreview =
    editable.length > 0 &&
    !tooManyRows &&
    eligibility.hasAnyField &&
    hasChanges &&
    !incompleteSetField &&
    !busy;

  const showApplyButton = Boolean(
    preview &&
      preview.can_apply &&
      !preview.requires_shortfall_confirmation &&
      !staleMsg &&
      !applyShortfall &&
      !err
  );

  const previewShortfallActive =
    preview && preview.requires_shortfall_confirmation && (preview.shortfalls?.length ?? 0) > 0;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
      title={`Edit selected transactions (${selectedEvents.length})`}
      description="Apply one uniform change across the editable rows. Every field defaults to leaving existing values untouched."
      className="w-[min(640px,calc(100vw-32px))] max-h-[82vh] overflow-auto"
      footer={
        <>
          <Button onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          {!preview ? (
            <Button
              variant="primary"
              disabled={!canPreview}
              onClick={() => void runPreview(excludedIds)}
            >
              {busy ? "Previewing…" : "Preview changes"}
            </Button>
          ) : (
            <>
              <Button disabled={busy} onClick={() => void runPreview(excludedIds)}>
                Refresh preview
              </Button>
              {showApplyButton && (
                <Button
                  variant="primary"
                  disabled={busy}
                  onClick={() => void runApply(false)}
                >
                  {busy ? "Applying…" : "Apply changes"}
                </Button>
              )}
            </>
          )}
        </>
      }
    >
      <div className="space-y-4 text-sm">
        {locked.length > 0 && (
          <Callout
            tone="warning"
            title={`${locked.length} selected row${locked.length === 1 ? "" : "s"} cannot be edited in bulk and will be skipped`}
          >
            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs">
              {locked.map(({ event, reason }) => (
                <li key={event.id}>
                  #{event.id} ({event.trade_date} {eventTypeLabel(event.event_type)}): {reason}
                </li>
              ))}
            </ul>
          </Callout>
        )}

        {editable.length === 0 && (
          <Callout tone="error">
            None of the selected transactions can be edited in bulk.
          </Callout>
        )}

        {tooManyRows && (
          <Callout tone="error">
            Bulk edit supports at most {MAX_BULK_EDIT_ROWS} transactions at a time. Clear some rows
            and try again.
          </Callout>
        )}

        {editable.length > 0 && !tooManyRows && !eligibility.hasAnyField && (
          <Callout tone="warning">
            No uniform fields apply to every selected transaction. Select rows of the same type or
            currency to edit them together.
          </Callout>
        )}

        {editable.length > 0 && !tooManyRows && eligibility.hasAnyField && (
          <div className="space-y-3 rounded-box border border-rule bg-surface-sunken p-3">
            {eligibility.eventType.show && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Field label="Event type">
                  <NativeSelect
                    value={draft.eventTypeMode}
                    onChange={(e) => {
                      const mode = e.target.value as "unchanged" | "set";
                      updateDraft({
                        eventTypeMode: mode,
                        eventType:
                          mode === "set"
                            ? draft.eventType || eligibility.eventType.allowedTypes[0] || ""
                            : "",
                      });
                    }}
                  >
                    <option value="unchanged">Leave unchanged</option>
                    <option value="set">Change to…</option>
                  </NativeSelect>
                </Field>
                {draft.eventTypeMode === "set" && (
                  <Field label="New event type">
                    <NativeSelect
                      value={draft.eventType}
                      onChange={(e) => updateDraft({ eventType: e.target.value })}
                    >
                      {eligibility.eventType.allowedTypes.map((t) => (
                        <option key={t} value={t}>
                          {eventTypeLabel(t)}
                        </option>
                      ))}
                    </NativeSelect>
                  </Field>
                )}
              </div>
            )}

            {eligibility.fees.show ? (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Field label={feesLabelForCurrency(eligibility.fees.currency)}>
                  <NativeSelect
                    value={draft.feesMode}
                    onChange={(e) =>
                      updateDraft({ feesMode: e.target.value as "unchanged" | "set" })
                    }
                  >
                    <option value="unchanged">Leave unchanged</option>
                    <option value="set">Set value</option>
                  </NativeSelect>
                </Field>
                {draft.feesMode === "set" && (
                  <Field label={`New ${feesLabelForCurrency(eligibility.fees.currency).toLowerCase()}`}>
                    <Input
                      inputMode="decimal"
                      placeholder="0"
                      value={draft.fees}
                      onChange={(e) => updateDraft({ fees: e.target.value })}
                    />
                  </Field>
                )}
              </div>
            ) : (
              eligibility.fees.disabledReason && (
                <p className="text-xs text-ink-muted">{eligibility.fees.disabledReason}</p>
              )
            )}

            {eligibility.costKnown.show ? (
              <div className="space-y-1">
                <Field label="Cost known">
                  <NativeSelect
                    value={draft.costKnownMode}
                    onChange={(e) =>
                      updateDraft({
                        costKnownMode: e.target.value as "unchanged" | "unknown",
                      })
                    }
                  >
                    <option value="unchanged">Leave unchanged</option>
                    <option value="unknown">Mark cost unknown</option>
                  </NativeSelect>
                </Field>
                {eligibility.costKnown.note && (
                  <p className="text-xs text-ink-muted">{eligibility.costKnown.note}</p>
                )}
              </div>
            ) : (
              eligibility.costKnown.note && (
                <p className="text-xs text-ink-muted">{eligibility.costKnown.note}</p>
              )
            )}

            {eligibility.acquiredOn.show && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Field label="Purchase date">
                  <NativeSelect
                    value={draft.acquiredOnMode}
                    onChange={(e) =>
                      updateDraft({ acquiredOnMode: e.target.value as BulkFieldMode })
                    }
                  >
                    {MODE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.value === "clear" ? "Clear purchase date" : opt.label}
                      </option>
                    ))}
                  </NativeSelect>
                </Field>
                {draft.acquiredOnMode === "set" && (
                  <Field label="Date (YYYY-MM-DD)">
                    <Input
                      type="date"
                      value={draft.acquiredOn}
                      onChange={(e) => updateDraft({ acquiredOn: e.target.value })}
                    />
                  </Field>
                )}
              </div>
            )}

            {eligibility.linkedVestKey.show && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Field label="Linked RSU vest">
                  <NativeSelect
                    value={draft.linkedVestKeyMode}
                    onChange={(e) => {
                      const mode = e.target.value as BulkFieldMode;
                      updateDraft({
                        linkedVestKeyMode: mode,
                        linkedVestKey:
                          mode === "set"
                            ? draft.linkedVestKey ||
                              eligibility.linkedVestKey.options[0]?.value ||
                              ""
                            : "",
                      });
                    }}
                  >
                    <option value="unchanged">Leave unchanged</option>
                    {!eligibility.linkedVestKey.canUnlinkOnly && (
                      <option value="set">Link to vest…</option>
                    )}
                    {eligibility.linkedVestKey.hasAnyLinked && (
                      <option value="clear">Unlink (use FIFO)</option>
                    )}
                  </NativeSelect>
                </Field>
                {draft.linkedVestKeyMode === "set" && (
                  <Field label="RSU vest">
                    <NativeSelect
                      value={draft.linkedVestKey}
                      onChange={(e) => updateDraft({ linkedVestKey: e.target.value })}
                    >
                      {eligibility.linkedVestKey.options.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </NativeSelect>
                  </Field>
                )}
              </div>
            )}

            {eligibility.grantNumber.show && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Field label="Grant number">
                  <NativeSelect
                    value={draft.grantNumberMode}
                    onChange={(e) =>
                      updateDraft({ grantNumberMode: e.target.value as BulkFieldMode })
                    }
                  >
                    {MODE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </NativeSelect>
                </Field>
                {draft.grantNumberMode === "set" && (
                  <Field label="New grant number">
                    <Input
                      value={draft.grantNumber}
                      placeholder="e.g. G-1042"
                      onChange={(e) => updateDraft({ grantNumber: e.target.value })}
                    />
                  </Field>
                )}
              </div>
            )}

            {eligibility.dividendTaxCountry.show && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Field label="Dividend tax country">
                  <NativeSelect
                    value={draft.dividendTaxCountryMode}
                    onChange={(e) =>
                      updateDraft({
                        dividendTaxCountryMode: e.target.value as BulkFieldMode,
                      })
                    }
                  >
                    {MODE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </NativeSelect>
                </Field>
                {draft.dividendTaxCountryMode === "set" && (
                  <Field label="Country code or name">
                    <Input
                      value={draft.dividendTaxCountry}
                      placeholder="e.g. US"
                      onChange={(e) => updateDraft({ dividendTaxCountry: e.target.value })}
                    />
                  </Field>
                )}
              </div>
            )}
            {incompleteSetField && (
              <p className="text-xs text-warning">
                Enter a value for each field set to update, or choose Clear / Leave unchanged.
              </p>
            )}
          </div>
        )}

        {err && <Callout tone="error">{err}</Callout>}

        {staleMsg && (
          <Callout
            tone="warning"
            title="Transactions changed since preview"
            action={
              <Button size="sm" disabled={busy} onClick={() => void runPreview(excludedIds)}>
                Refresh preview
              </Button>
            }
          >
            {staleMsg}
          </Callout>
        )}

        {applyShortfall && (
          <ShortfallNotice
            shortfalls={applyShortfall.shortfalls}
            message={applyShortfall.message}
            busy={busy}
            confirmLabel="Apply anyway"
            onConfirm={() => void runApply(true, applyShortfall.signature)}
            onCancel={() => setApplyShortfall(null)}
          />
        )}

        {preview && !applyShortfall && (
          <div className="space-y-3">
            {(preview.blocking_errors ?? []).length > 0 && (
              <Callout tone="error" title="Fix before applying">
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs">
                  {(preview.blocking_errors ?? []).map((m, idx) => (
                    <li key={idx}>{m}</li>
                  ))}
                </ul>
              </Callout>
            )}

            {(preview.warnings ?? []).length > 0 && (
              <Callout tone="warning">
                <ul className="list-disc space-y-0.5 pl-4 text-xs">
                  {(preview.warnings ?? []).map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </Callout>
            )}

            {previewShortfallActive && preview.shortfall_message && (
              <ShortfallNotice
                shortfalls={preview.shortfalls ?? []}
                message={preview.shortfall_message}
                busy={busy}
                confirmLabel="Apply anyway"
                onConfirm={() => void runApply(true, preview.shortfalls_signature)}
                onCancel={() => setPreview(null)}
              />
            )}

            {preview.overall_impact && preview.overall_impact.holdings_affected > 0 && (
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-box border border-rule bg-surface-raised px-3 py-2 text-xs text-ink-muted">
                <span>
                  Holdings affected:{" "}
                  <strong className="text-ink">{preview.overall_impact.holdings_affected}</strong>
                </span>
                {Number(preview.overall_impact.delta_realized_gain) !== 0 && (
                  <span>
                    Realized gain change:{" "}
                    <Money
                      value={preview.overall_impact.delta_realized_gain}
                      privacy={privacy}
                      decimals={2}
                    />
                  </span>
                )}
                {Number(preview.overall_impact.delta_estimated_tax) !== 0 && (
                  <span>
                    Est. tax change:{" "}
                    <Money
                      value={preview.overall_impact.delta_estimated_tax}
                      privacy={privacy}
                      decimals={2}
                    />
                  </span>
                )}
              </div>
            )}

            <div className="max-h-64 divide-y divide-rule overflow-auto rounded-box border border-rule bg-surface-raised">
              {(preview.operations ?? []).map((op) => {
                const eid = op.event_id ?? 0;
                const included = !excludedIds.has(eid);
                const rowCurrency = currencyById.get(eid) ?? "INR";
                const statusTone =
                  op.status === "ready"
                    ? "gain"
                    : op.status === "blocked" || op.status === "stale"
                    ? "loss"
                    : "neutral";
                const statusLabel =
                  op.status === "unchanged"
                    ? "Already matches"
                    : op.status.charAt(0).toUpperCase() + op.status.slice(1);
                return (
                  <div key={`${op.index}-${eid}`} className="space-y-1.5 p-2.5 text-xs">
                    <div className="flex items-start justify-between gap-2">
                      <label className="flex items-start gap-2 cursor-pointer">
                        <Checkbox
                          aria-label={`Include transaction ${eid}`}
                          checked={included}
                          disabled={busy}
                          onCheckedChange={(checked) => {
                            const next = new Set(excludedIds);
                            if (checked) next.delete(eid);
                            else next.add(eid);
                            setExcludedIds(next);
                            setPreview(null);
                            setExpectedSnapshots({});
                            void runPreview(next);
                          }}
                        />
                        <span className="min-w-0">
                          <span className="font-semibold text-ink">
                            #{eid} · {op.trade_date} · {eventTypeLabel(op.event_type ?? "")}
                          </span>
                          {op.instrument_name && (
                            <span className="block text-ink-muted">
                              {op.instrument_name}
                              {op.account_label ? ` · ${op.account_label}` : ""}
                              {op.owner_pan_masked ? ` (${op.owner_pan_masked})` : ""}
                            </span>
                          )}
                        </span>
                      </label>
                      <Badge tone={statusTone}>{statusLabel}</Badge>
                    </div>
                    {(op.field_diffs ?? []).length > 0 ? (
                      <ul className="space-y-0.5 pl-6 text-ink-muted">
                        {(op.field_diffs ?? []).map((d) => {
                          const isMoneyField = MONEY_DIFF_FIELDS.has(d.field);
                          const diffCurrency = INR_ONLY_MONEY_DIFF_FIELDS.has(d.field)
                            ? "INR"
                            : rowCurrency;
                          return (
                            <li key={d.field} className="flex flex-wrap items-center gap-1">
                              <span className="font-medium text-ink">
                                {bulkDiffFieldLabel(d.field)}:
                              </span>
                              {isMoneyField && d.before ? (
                                <Money value={d.before} privacy={privacy} decimals={2} currency={diffCurrency} />
                              ) : (
                                <span>{formatBulkDiffValue(d.field, d.before)}</span>
                              )}
                              <span aria-hidden>→</span>
                              {isMoneyField && d.after ? (
                                <Money value={d.after} privacy={privacy} decimals={2} currency={diffCurrency} />
                              ) : (
                                <span className="text-ink">
                                  {formatBulkDiffValue(d.field, d.after)}
                                </span>
                              )}
                              {d.derived && <span className="text-2xs">(derived)</span>}
                            </li>
                          );
                        })}
                      </ul>
                    ) : (
                      op.message && op.status !== "ready" && op.status !== "unchanged" && (
                        <p className="pl-6 text-ink-muted">{op.message}</p>
                      )
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </Dialog>
  );
};
