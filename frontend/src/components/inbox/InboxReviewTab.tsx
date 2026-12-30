import {
  AlertTriangle,
  Bot,
  Check,
  Download,
  RefreshCw,
  RotateCcw,
  Undo2,
} from "../ui/icons";
import React, { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { ApiError, apiBlob, apiJson } from "../../lib/api";
import { downloadBlob } from "../../lib/download";
import { formatDayMonth, formatIst, formatIstDate, todayIst } from "../../lib/istDate";
import { isBalanceAsset } from "../../lib/manualAccounts";
import { hidesEventUnitsAndPrice } from "../../lib/holdingsPanel";
import { accountLabel, maskPan, maskPanText } from "../../lib/pan";
import { maskInrText } from "../../lib/privacy";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { sourceKindLabel } from "../../lib/sourceLabels";
import { Money } from "../money/Money";
import { PanText } from "../common/PanText";
import { ResultMessage } from "../common/ResultMessage";
import { leavePanel, panelHasTypedText } from "../shell/RightPanel";
import {
  Badge,
  Button,
  buttonClass,
  Callout,
  Card,
  Checkbox,
  Input,
  NativeSelect,
} from "../ui";
import { cx } from "../ui/cx";
import type { Tone } from "../ui";
import { groupDigits, unitsText } from "../../lib/units";
import { eventTypeLabel } from "../../lib/labels";
import { BeforeAfter, HoldingImpactList } from "./HoldingImpactList";
import { RequestPane } from "./RequestPane";
import {
  FigureRow,
  HoldingLink,
  PartHeading,
  RequestIcon,
  RequestRow,
  RequestTitle,
  requestKind,
  splitOwnTitle,
  outcome,
  TextWithLinks,
  titleSaysOperation,
  TotalsImpact,
  WebLink,
} from "./ReviewParts";

type PanDto = components["schemas"]["PanDto"];
type ReviewItemSummaryDto = components["schemas"]["ReviewItemSummaryDto"];
type ReviewItemListResponse = components["schemas"]["ReviewItemListResponse"];
type ReviewItemDetailDto = components["schemas"]["ReviewItemDetailDto"];
type ReviewPreviewResponse = components["schemas"]["ReviewPreviewResponse"];
type ReviewChangeSetOpEffectDto = components["schemas"]["ReviewChangeSetOpEffectDto"];

function opStatusBadge(status: string, excluded = false): { label: string; tone: Tone } {
  if (status === "stale" && excluded) {
    return {
      label: "Skipped (changed)",
      tone: "neutral",
    };
  }
  if (status === "ready") {
    return {
      label: "Ready",
      tone: "gain",
    };
  }
  if (status === "stale") {
    return {
      label: "Changed since proposed",
      tone: "warning",
    };
  }
  if (status === "blocked") {
    return {
      label: "Blocked",
      tone: "loss",
    };
  }
  return {
    label: "Skipped",
    tone: "neutral",
  };
}

const dayAndTime = (ts: string) =>
  `${formatDayMonth(formatIstDate(ts))} at ${formatIst(ts).slice(11, 16)}`;

const settledDay = (item: ReviewItemSummaryDto) =>
  formatDayMonth(formatIstDate(item.resolved_at || item.updated_at));


function isPreviewStaleError(err: unknown): boolean {
  if (!(err instanceof ApiError) || err.status !== 409) return false;
  const body = err.body as { code?: unknown } | undefined;
  return body?.code === "preview_stale" || /preview.*out of date/i.test(err.message);
}

function isPasswordRequiredError(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  return (err.body as { code?: unknown } | undefined)?.code === "password_required";
}

function needsColumnsMatched(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  return (err.body as { code?: unknown } | undefined)?.code === "column_mapping_required";
}

const AMOUNT_FIELDS = new Set([
  "price",
  "amount",
  "fees",
  "employee_amount",
  "employer_amount",
  "voluntary_amount",
  "taxable_corpus",
  "salary_tax_withheld",
  "employer_tax_inr_per_share",
]);
/** A stored value of a proposed edit or deletion, exact, or masked in privacy mode. */
function rowValue(
  op: ReviewChangeSetOpEffectDto,
  field: string,
  value: unknown,
  privacy: boolean
): string {
  if (value === null || value === undefined || value === "") return "—";
  // The units of a balance asset can be rupees too.
  const isAmount =
    AMOUNT_FIELDS.has(field) || (field === "quantity" && isBalanceAsset(op.instrument_kind ?? ""));
  if (privacy && isAmount) return "₹ •••••";
  return field === "quantity" || AMOUNT_FIELDS.has(field) ? groupDigits(String(value)) : String(value);
}

/** A connected app wrote this, so any number in it can be an amount. */
function reasonText(reason: string, privacy: boolean): string {
  const safe = maskPanText(reason);
  return privacy ? safe.replace(/\d[\d,.]*/g, "•••") : safe;
}

/** A title, label or quote a connected app may have written. A split keeps its ratio and date. */
function appText(
  text: string | null | undefined,
  changeSetKind: string | null | undefined,
  privacy: boolean
): string {
  const safe = maskPanText(text);
  if (changeSetKind === "transaction") return reasonText(safe, privacy);
  return privacy ? maskInrText(safe) : safe;
}

/** The request to open again on the way back from a holding. */
const cameFrom: { current: number | null } = { current: null };

/** A statement's rows past this many are counted, not listed. */
const MOST_ROWS = 100;

const ONE_AT_A_TIME = "(max-width: 1023.98px)";

/** The request this browser history entry has open over the list. */
const openInHistory = (): number | null => {
  const open: unknown = (window.history.state as { reviewItem?: unknown } | null)?.reviewItem;
  return typeof open === "number" ? open : null;
};

/** A balance's quantity can be its amount, so it is never printed as units. */
const hasUnits = (ev: Parameters<typeof hidesEventUnitsAndPrice>[0] & { quantity: string }) =>
  !hidesEventUnitsAndPrice(ev) && Number(ev.quantity) !== 0;

const InboxReviewTab: React.FC<{
  pans: PanDto[];
  privacy: boolean;
  reviewQueueVersion?: string;
  onMutated?: () => Promise<void> | void;
  onQueueStatus?: (pendingCount: number, version: string) => void;
  /** Show a waiting file on the Import tab, where its columns can be matched. */
  onOpenInImport?: (file: File) => void;
  importBusy?: boolean;
}> = ({
  pans,
  privacy,
  reviewQueueVersion = "",
  onMutated,
  onQueueStatus,
  onOpenInImport,
  importBusy = false,
}) => {
  const [items, setItems] = useState<ReviewItemSummaryDto[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(
    () => openInHistory() ?? cameFrom.current
  );
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;
  const [detail, setDetail] = useState<ReviewItemDetailDto | null>(null);
  const [preview, setPreview] = useState<ReviewPreviewResponse | null>(null);
  const [ownerChoices, setOwnerChoices] = useState<Record<string, unknown>>({});
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  // With `item`, it is about a request that isn't the one selected any more.
  const [error, setError] = useState<string | { item: ReviewItemDetailDto; why: string } | null>(null);
  const [staleMessage, setStaleMessage] = useState<string | null>(null);
  const [done, setDone] = useState<{ verb: string; item: ReviewItemDetailDto } | null>(null);
  const [pdfPassword, setPdfPassword] = useState("");
  const [passwordRequired, setPasswordRequired] = useState(false);
  const passwordRequiredRef = useRef(false);
  passwordRequiredRef.current = passwordRequired;
  const [columnsMessage, setColumnsMessage] = useState<string | null>(null);
  const detailReqSeqRef = useRef(0);
  const listReqSeqRef = useRef(0);
  const onQueueStatusRef = useRef(onQueueStatus);
  onQueueStatusRef.current = onQueueStatus;
  const detailRef = useRef<HTMLDivElement>(null);
  const oneAtATime = useMediaQuery(ONE_AT_A_TIME);
  const [opened, setOpened] = useState(() => openInHistory() !== null);
  const listRef = useRef<HTMLDivElement>(null);
  const goneRef = useRef(false);

  const loadList = useCallback(async () => {
    const reqId = ++listReqSeqRef.current;
    setLoadingList(true);
    try {
      const res = await apiJson<ReviewItemListResponse>("/api/review-items?state=all");
      if (listReqSeqRef.current !== reqId) return;
      setListError(null);
      setItems(res.items);
      onQueueStatusRef.current?.(res.pending_count, res.review_queue_version);
      const open = selectedIdRef.current;
      if (open !== null && !res.items.some((it) => it.id === open)) {
        // Never swap another request in under the owner's finger.
        goneRef.current = true;
        setOpened(false);
        if (openInHistory() !== null) window.history.replaceState(null, "");
        setDone(null);
        setError("The request you had open is no longer in the queue.");
      }
      setSelectedId((prev) => {
        if (prev !== null && res.items.some((it) => it.id === prev)) return prev;
        const firstPending = res.items.find((it) => it.state === "pending");
        return firstPending ? firstPending.id : res.items[0]?.id ?? null;
      });
    } catch (err) {
      if (listReqSeqRef.current !== reqId) return;
      setListError(err instanceof Error ? err.message : "The server did not answer.");
    } finally {
      if (listReqSeqRef.current === reqId) setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList, reviewQueueVersion]);

  useEffect(() => {
    cameFrom.current = null;
  }, []);

  const loadDetailAndPreview = useCallback(
    async (
      itemId: number,
      choicesOverride?: Record<string, unknown>,
      { keepError = false }: { keepError?: boolean } = {}
    ) => {
      const reqId = ++detailReqSeqRef.current;
      // A refresh this replaces won't clear its own busy state.
      setBusyAction((busy) => (busy === "preview" ? null : busy));
      setLoadingDetail(true);
      if (!keepError) setError(null);
      setStaleMessage(null);
      setPasswordRequired(false);
      setColumnsMessage(null);
      setPdfPassword("");
      try {
        const d = await apiJson<ReviewItemDetailDto>(`/api/review-items/${itemId}`);
        if (detailReqSeqRef.current !== reqId) return;
        setDetail(d);
        // Never show one request's figures under another's name.
        setPreview((prev) => (prev?.item_id === itemId ? prev : null));
        const choices = choicesOverride ?? (d.owner_choices as Record<string, unknown>) ?? {};
        setOwnerChoices(choices);
        if (d.state === "pending") {
          const p = await apiJson<ReviewPreviewResponse>(`/api/review-items/${itemId}/preview`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ owner_choices: choices }),
          });
          if (detailReqSeqRef.current !== reqId) return;
          setPreview(p);
          setOwnerChoices((p.owner_choices as Record<string, unknown>) ?? choices);
        } else {
          setPreview(null);
        }
      } catch (err) {
        if (detailReqSeqRef.current !== reqId) return;
        const msg = err instanceof Error ? err.message : "Failed to load item preview.";
        setDone(null);
        if (isPasswordRequiredError(err)) {
          setPasswordRequired(true);
        }
        setPreview(null);
        setDetail((prev) => (prev?.id === itemId ? prev : null));
        if (needsColumnsMatched(err)) setColumnsMessage(msg);
        else setError(msg);
      } finally {
        if (detailReqSeqRef.current === reqId) {
          setLoadingDetail(false);
        }
      }
    },
    []
  );

  useEffect(() => {
    const keepError = goneRef.current;
    goneRef.current = false;
    if (selectedId !== null) {
      void loadDetailAndPreview(selectedId, undefined, { keepError });
    } else {
      setDetail(null);
      setPreview(null);
    }
  }, [selectedId, loadDetailAndPreview]);

  // The open item was approved, rejected or undone somewhere else: show what it is now.
  useEffect(() => {
    if (busyAction !== null || detail === null || detail.id !== selectedId) return;
    const listed = items.find((it) => it.id === detail.id);
    if (listed && listed.state !== detail.state && listed.updated_at > detail.updated_at) {
      void loadDetailAndPreview(detail.id, undefined, { keepError: true });
    }
  }, [items, detail, selectedId, busyAction, loadDetailAndPreview]);

  /** End an action, unless another one has started since on a different request. */
  const finished = (action: string) => setBusyAction((busy) => (busy === action ? null : busy));

  /** Whether the request an answer is about is still the one selected. */
  const stillSelected = (item: ReviewItemDetailDto) => selectedIdRef.current === item.id;

  /** Say why an action failed. A refusal can mean that the item has changed, so reload the list. */
  const actionFailed = async (err: unknown, fallback: string, item: ReviewItemDetailDto) => {
    const why = err instanceof Error ? err.message : fallback;
    setError(stillSelected(item) ? why : { item, why });
    if (err instanceof ApiError && err.status === 409) await loadList();
  };

  const selectItem = (id: number) => {
    setSelectedId(id);
    if (!oneAtATime) return;
    setDone(null);
    setOpened(true);
    // So that the browser's Back closes the request.
    if (openInHistory() === null) window.history.pushState({ reviewItem: id }, "");
  };

  /**
   * Forget a password typed but not used yet. One that has opened the file is kept, because
   * Approve sends it again.
   */
  const forgetTypedPassword = useCallback(() => {
    if (!passwordRequiredRef.current) return;
    // An unlock still on its way must not open the file after the owner has left.
    detailReqSeqRef.current += 1;
    setBusyAction((busy) => (busy === "preview" ? null : busy));
    setLoadingDetail(false);
    setPdfPassword("");
  }, []);

  const closeRequest = () => {
    if (openInHistory() !== null) {
      window.history.back();
      return;
    }
    forgetTypedPassword();
    setOpened(false);
  };

  // A wide window has room for both, so nothing is open over the list any more.
  useEffect(() => {
    if (oneAtATime || !opened) return;
    setOpened(false);
    if (openInHistory() !== null) window.history.replaceState(null, "");
  }, [oneAtATime, opened]);

  // An approved request's row has moved, so the panel can't give the focus back to it.
  const wasOpened = useRef(opened);
  useEffect(() => {
    const closed = wasOpened.current && !opened;
    wasOpened.current = opened;
    if (!closed) return;
    const timer = window.setTimeout(() => {
      if (document.activeElement !== document.body) return;
      listRef.current?.querySelector<HTMLElement>(`[data-request="${selectedIdRef.current}"]`)?.focus();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [opened]);

  useEffect(() => {
    const onPop = () => {
      const id = openInHistory();
      if (id === null && panelHasTypedText()) {
        window.history.pushState({ reviewItem: selectedIdRef.current }, "");
        leavePanel(() => window.history.back());
        return;
      }
      if (id !== null) setSelectedId(id);
      else forgetTypedPassword();
      setOpened(id !== null);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [forgetTypedPassword]);

  // The pressed button is gone once the item changes state; keep the keyboard where it was.
  useEffect(() => {
    if (done && document.activeElement === document.body) {
      detailRef.current?.focus({ preventScroll: true });
    }
  }, [done]);

  const refreshPreview = async (
    nextChoices?: Record<string, unknown>,
    passwordOverride?: string
  ) => {
    if (!detail) return;
    const reqId = ++detailReqSeqRef.current;
    const choices = nextChoices ?? ownerChoices;
    const effPassword = passwordOverride !== undefined ? passwordOverride : pdfPassword;
    setBusyAction("preview");
    setError(null);
    setStaleMessage(null);
    try {
      const p = await apiJson<ReviewPreviewResponse>(`/api/review-items/${detail.id}/preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          owner_choices: choices,
          ...(effPassword ? { password: effPassword } : {}),
        }),
      });
      if (detailReqSeqRef.current !== reqId) return;
      setPasswordRequired(false);
      setColumnsMessage(null);
      setPreview(p);
      setOwnerChoices((p.owner_choices as Record<string, unknown>) ?? choices);
    } catch (err) {
      if (detailReqSeqRef.current !== reqId) return;
      const msg = err instanceof Error ? err.message : "Failed to refresh preview.";
      setDone(null);
      if (isPasswordRequiredError(err)) {
        setPasswordRequired(true);
      }
      if (needsColumnsMatched(err)) {
        setPreview(null);
        setColumnsMessage(msg);
      } else await actionFailed(err, msg, detail);
    } finally {
      if (detailReqSeqRef.current === reqId) {
        setBusyAction(null);
        setLoadingDetail(false);
      }
    }
  };

  const handleApprove = async () => {
    if (!detail || !preview) return;
    setBusyAction("approve");
    setError(null);
    setStaleMessage(null);
    setDone(null);
    try {
      const updated = await apiJson<ReviewItemDetailDto>(`/api/review-items/${detail.id}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preview_revision: preview.preview_revision,
          owner_choices: ownerChoices,
          ...(pdfPassword ? { password: pdfPassword } : {}),
        }),
      });
      if (stillSelected(updated)) {
        setDetail(updated);
        setPreview(null);
        setPdfPassword("");
        setPasswordRequired(false);
      }
      setDone({ verb: "Approved", item: updated });
      await loadList();
      await onMutated?.();
    } catch (err) {
      if (isPreviewStaleError(err) && stillSelected(detail)) {
        setStaleMessage(
          err instanceof Error
            ? err.message
            : "This preview is out of date. Refresh preview to review the latest impact."
        );
      } else {
        await actionFailed(err, "Failed to approve item.", detail);
      }
    } finally {
      finished("approve");
    }
  };

  const handleReject = async () => {
    if (!detail) return;
    setBusyAction("reject");
    setError(null);
    setDone(null);
    try {
      const updated = await apiJson<ReviewItemDetailDto>(`/api/review-items/${detail.id}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (stillSelected(updated)) {
        setDetail(updated);
        setPreview(null);
      }
      setDone({ verb: "Rejected", item: updated });
      await loadList();
      await onMutated?.();
    } catch (err) {
      await actionFailed(err, "Failed to reject item.", detail);
    } finally {
      finished("reject");
    }
  };

  const handleReopen = async () => {
    if (!detail) return;
    setBusyAction("reopen");
    setError(null);
    setDone(null);
    try {
      const updated = await apiJson<ReviewItemDetailDto>(`/api/review-items/${detail.id}/reopen`, {
        method: "POST",
      });
      if (stillSelected(updated)) setDetail(updated);
      setDone({ verb: "Reopened", item: updated });
      await loadList();
      if (stillSelected(updated)) await loadDetailAndPreview(updated.id);
      await onMutated?.();
    } catch (err) {
      await actionFailed(err, "Failed to reopen item.", detail);
    } finally {
      finished("reopen");
    }
  };

  const handleUndo = async () => {
    if (!detail) return;
    setBusyAction("undo");
    setError(null);
    setDone(null);
    try {
      const updated = await apiJson<ReviewItemDetailDto>(`/api/review-items/${detail.id}/undo`, {
        method: "POST",
      });
      if (stillSelected(updated)) setDetail(updated);
      setDone({ verb: "Undid", item: updated });
      await loadList();
      await onMutated?.();
    } catch (err) {
      await actionFailed(err, "Failed to undo item.", detail);
    } finally {
      finished("undo");
    }
  };

  /** Fetch the waiting file and hand it on, under the name its sender gave it. */
  const withWaitingFile = async (action: string, use: (blob: Blob, name: string) => void) => {
    if (!detail) return;
    setBusyAction(action);
    setError(null);
    try {
      const blob = await apiBlob(`/api/review-items/${detail.id}/file`);
      use(blob, detail.filename || "statement");
    } catch (err) {
      await actionFailed(err, "Failed to load the file.", detail);
    } finally {
      finished(action);
    }
  };

  const pendingItems = items.filter((it) => it.state === "pending");
  const resolvedItems = items.filter((it) => it.state !== "pending");

  const stmtPrev = preview?.statement_preview ?? null;
  const csPrev = preview?.change_set_preview ?? null;
  const csOps: ReviewChangeSetOpEffectDto[] = csPrev?.operations ?? [];
  const isTxnChangeSet =
    detail?.change_set_kind === "transaction" ||
    csOps.some((o) => o.op === "transaction_edit" || o.op === "transaction_delete");
  const editOps = csOps.filter((o) => o.op === "transaction_edit");
  const deleteOps = csOps.filter((o) => o.op === "transaction_delete");

  const excludedIndices: number[] = Array.isArray(ownerChoices.excluded_indices)
    ? (ownerChoices.excluded_indices as number[])
    : [];
  const excludedSet = new Set(excludedIndices);
  const selectedStaleCount = csOps.filter(
    (o) => o.status === "stale" && !excludedSet.has(o.index)
  ).length;

  const applyExcludedIndices = (nextSet: Set<number>) => {
    const nextChoices: Record<string, unknown> = {
      ...ownerChoices,
      excluded_indices: Array.from(nextSet).sort((a, b) => a - b),
      confirm_shortfall: false,
      confirmed_shortfalls_signature: "",
    };
    setOwnerChoices(nextChoices);
    void refreshPreview(nextChoices);
  };

  const toggleOpIndex = (op: ReviewChangeSetOpEffectDto) => {
    if (!detail || detail.state !== "pending") return;
    const nextSet = new Set(excludedSet);
    const shouldExclude = !nextSet.has(op.index);
    const indicesToToggle = [op.index];
    if (op.linked_group_id) {
      for (const peer of csOps) {
        if (peer.linked_group_id === op.linked_group_id && peer.index !== op.index) {
          indicesToToggle.push(peer.index);
        }
      }
    }
    for (const idx of indicesToToggle) {
      if (shouldExclude) {
        nextSet.add(idx);
      } else {
        nextSet.delete(idx);
      }
    }
    applyExcludedIndices(nextSet);
  };

  const untickAllStaleRows = () => {
    if (!detail || detail.state !== "pending") return;
    const nextSet = new Set(excludedSet);
    for (const op of csOps) {
      if (op.status === "stale") {
        nextSet.add(op.index);
        if (op.linked_group_id) {
          for (const peer of csOps) {
            if (peer.linked_group_id === op.linked_group_id) {
              nextSet.add(peer.index);
            }
          }
        }
      }
    }
    applyExcludedIndices(nextSet);
  };

  const panConfirmations =
    (ownerChoices.pan_confirmations as Record<string, string> | undefined) ?? {};
  const depositoryAnswers =
    (ownerChoices.depository_answers as Record<string, string> | undefined) ?? {};
  const conflictResolutions =
    (ownerChoices.conflict_resolutions as Record<string, string> | undefined) ?? {};
  const instrumentAnswers =
    (ownerChoices.instrument_answers as Record<string, string> | undefined) ?? {};
  const confirmForeignRupees = Boolean(ownerChoices.confirm_foreign_isin_rupees);
  const missingPan = Boolean(
    (stmtPrev?.unconfirmed_accounts ?? []).some(
      (u) => !u.is_secondary_joint_copy && u.pan_required && !panConfirmations[u.account_key]
    )
  );
  const missingDepository = Boolean(
    (stmtPrev?.depository_groups ?? []).some(
      (g) => g.needs_answer && !depositoryAnswers[g.group_key]
    )
  );
  const missingInstrumentAnswers = Boolean(
    (stmtPrev?.instrument_questions ?? []).some((q) => !instrumentAnswers[q.instrument_key])
  );
  const missingForeignRupees = Boolean(
    stmtPrev?.foreign_isin_rupee_confirmation_needed && !confirmForeignRupees
  );
  const arrived = detail?.id === selectedId;
  // The buttons act on the request shown, so they wait until it is the one selected.
  const idle = busyAction === null && arrived;
  const canApprove =
    arrived &&
    detail?.state === "pending" &&
    preview !== null &&
    !loadingDetail &&
    !staleMessage &&
    busyAction === null &&
    (detail.kind === "statement"
      ? !missingPan &&
        !missingDepository &&
        !missingInstrumentAnswers &&
        !missingForeignRupees
      : Boolean(csPrev?.can_apply));

  const computing = loadingDetail && !preview && detail?.state === "pending";
  // Keep the height while a preview loads, so the page doesn't jump.
  const heldHeight = useRef(0);
  const sheetRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!computing) heldHeight.current = sheetRef.current?.offsetHeight ?? 0;
  });

  const ownTitle = detail ? splitOwnTitle(detail) : null;
  const detailTitle = detail
    ? ownTitle?.company ?? appText(detail.title, detail.change_set_kind, privacy)
    : "";
  const opReasons = new Set([...editOps, ...deleteOps].map((o) => o.reason || ""));
  const sharedReason = opReasons.size === 1 ? [...opReasons][0] : "";
  const manyOwners = new Set(csOps.map((o) => o.owner_pan_masked)).size > 1;
  const oneOwner = !manyOwners && isTxnChangeSet ? csOps[0]?.owner_pan_masked : null;
  const guidance = String(
    detail?.options?.[0]?.operations?.[0]?.guidance ??
      "Open this holding to enter the exact terms from the official circular, or ask an AI agent connected via MCP to propose the full details."
  );
  const purposeText = String(detail?.options?.[0]?.operations?.[0]?.purpose_text ?? "");
  /** A scheme change's other leg is in another holding, so its own row has to name it. */
  const linkedHolding = (op: ReviewChangeSetOpEffectDto, eventId: number) =>
    csOps.find((o) => o.event_id === eventId)?.instrument_id ??
    (op.linked_group_id?.startsWith("rsu:") ? op.instrument_id : null);
  const holdingId = detail?.target_instrument_id ?? csPrev?.target_instrument_id;
  const shownOps = csOps.filter(
    (o) =>
      !(
        detail &&
        ownTitle &&
        csOps.length === 1 &&
        o.status === "ready" &&
        titleSaysOperation(detail.title, o.description)
      ) &&
      !(detail?.needs_details && o.message === guidance)
  );

  const gainsYears = csPrev?.gains_impacts ?? [];

  const stmtRows = stmtPrev?.diff_events ?? [];
  const shownRows = stmtRows.slice(0, MOST_ROWS);
  const stmtAccounts = new Set(stmtRows.map((r) => r.account_label));
  const accountInHeading = Number(stmtPrev?.new_count) > 0 && stmtAccounts.size === 1;
  const stmtCounts = stmtPrev
    ? [
        stmtPrev.duplicate_count > 0 &&
          `${stmtPrev.duplicate_count} duplicate${stmtPrev.duplicate_count === 1 ? "" : "s"}`,
        stmtPrev.conflict_count > 0 &&
          `${stmtPrev.conflict_count} conflict${stmtPrev.conflict_count === 1 ? "" : "s"}`,
        stmtPrev.snapshot_count > 0 &&
          `${stmtPrev.snapshot_count} balance${stmtPrev.snapshot_count === 1 ? "" : "s"}`,
      ].filter(Boolean)
    : [];
  const isHoldingNote = (w: string) =>
    /^Holdings (for .+: (adds|removes) [^;]+|unchanged for .+)\.$/.test(w);
  // A note that one row on the screen already says ("+60 units") isn't repeated.
  const stmtNotes: string[] = [];
  const signByRow = new Map<number, string>();
  for (const note of (stmtPrev?.warnings ?? []).filter(isHoldingNote)) {
    const m = /^Holdings for (.+): (adds|removes) (.+)\.$/.exec(note);
    const own = stmtRows.filter((row) => row.instrument_name === m?.[1]);
    const saidByRow =
      own.length === 1 &&
      shownRows.includes(own[0]) &&
      own[0].status === "new" &&
      hasUnits(own[0]) &&
      unitsText(own[0].quantity) === m?.[3];
    if (m && saidByRow) {
      signByRow.set(own[0].row_index, m[2] === "adds" ? "+" : "−");
    } else {
      stmtNotes.push(note);
    }
  }
  const stmtWarnings = (stmtPrev?.warnings ?? []).filter((w) => !isHoldingNote(w));

  const reasonLine = (reason: string) => (
    <>
      <span className="text-ink-muted">Reason: </span>
      {privacy ? reasonText(reason, privacy) : <TextWithLinks text={reason} />}
    </>
  );

  const describeOp = (op: ReviewChangeSetOpEffectDto) => ({
    name: (
      <HoldingLink instrumentId={op.instrument_id}>{op.instrument_name || "Transaction"}</HoldingLink>
    ),
    meta: (
      <>
        {eventTypeLabel(op.event_type ?? "")}
        {op.trade_date && ` on ${formatDayMonth(op.trade_date)}`}
        {op.account_label && ` · ${op.account_label}`}
        {op.event_id != null && (
          <>
            {" · "}
            <HoldingLink instrumentId={op.instrument_id} eventId={op.event_id}>
              #{op.event_id}
            </HoldingLink>
          </>
        )}
        {manyOwners && op.owner_pan_masked && (
          <>
            {" · "}
            <PanText pan={op.owner_pan_masked} privacy={privacy} />
          </>
        )}
      </>
    ),
  });


  const overList = oneAtATime && opened;
  const place = pendingItems.findIndex((it) => it.id === selectedId) + 1;

  const rememberWhereFrom = (e: React.MouseEvent) => {
    const link = (e.target as Element).closest("a");
    if (link?.getAttribute("href")?.startsWith("/holdings")) cameFrom.current = selectedId;
  };

  const messages = (
    <>
      {error && (
        <ResultMessage tone="error" onDismiss={() => setError(null)}>
          {typeof error === "string"
            ? error
            : `${appText(error.item.title, error.item.change_set_kind, privacy)}: ${error.why}`}
        </ResultMessage>
      )}
      {done && (
        <ResultMessage tone="success" onDismiss={() => setDone(null)}>
          {done.verb}
          {!(overList && done.item.id === selectedId) && (
            <> &quot;{appText(done.item.title, done.item.change_set_kind, privacy)}&quot;</>
          )}
          .
        </ResultMessage>
      )}
    </>
  );

  const actions = detail && (
    <div className={cx("rv-actions", overList && "rv-actions-foot")}>
      {detail.state === "pending" && (
        <>
          <Button
            variant="ghost"
            aria-label="Refresh preview"
            icon={<RefreshCw />}
            loading={busyAction === "preview"}
            disabled={!idle}
            onClick={() => void refreshPreview()}
          >
            Refresh
          </Button>
          <Button
            disabled={!idle}
            onClick={() => void handleReject()}
          >
            {busyAction === "reject"
              ? "Dismissing…"
              : detail.needs_details
                ? "Dismiss"
                : detail.inferred_from_prices && (detail.options?.length ?? 0) > 1
                  ? "Neither / Dismiss"
                  : "Reject"}
          </Button>
          {detail.needs_details && holdingId && (
            <HoldingLink instrumentId={holdingId} className={buttonClass("primary", "md", "rv-main-action")}>
              Open holding
            </HoldingLink>
          )}
          {!detail.needs_details && columnsMessage === null && (
            <Button
              className="rv-main-action"
              variant="primary"
              icon={<Check />}
              disabled={!canApprove}
              onClick={() => void handleApprove()}
            >
              {busyAction === "approve" ? "Approving…" : "Approve"}
            </Button>
          )}
        </>
      )}
      {detail.state === "applied" && (
        <Button
          className="rv-main-action"
          icon={<Undo2 />}
          disabled={!idle}
          onClick={() => void handleUndo()}
        >
          {busyAction === "undo" ? "Undoing…" : "Undo"}
        </Button>
      )}
      {(detail.state === "rejected" ||
        detail.state === "undone" ||
        detail.state === "failed") && (
        <Button
          className="rv-main-action"
          icon={<RotateCcw />}
          disabled={!idle}
          onClick={() => void handleReopen()}
        >
          {busyAction === "reopen" ? "Reopening…" : "Reopen"}
        </Button>
      )}
    </div>
  );

  return (
    <div className="space-y-4">
      {!overList && messages}

      {listError && !(loadingList && items.length === 0) && (
        <Callout
          tone="error"
          title={
            items.length === 0
              ? "The review queue couldn't be loaded"
              : "This list couldn't be refreshed, so it may be out of date"
          }
          action={
            <Button size="sm" icon={<RefreshCw />} onClick={() => void loadList()} loading={loadingList}>
              Try again
            </Button>
          }
        >
          {listError}
        </Callout>
      )}

      {loadingList && items.length === 0 ? (
        <Card className="p-6 text-base text-ink-muted">
          Loading review queue…
        </Card>
      ) : items.length === 0 && listError ? null : items.length === 0 ? (
        <Card className="p-6 text-center space-y-2">
          <p className="text-md font-semibold">Nothing waiting for review</p>
          <p className="text-sm text-ink-muted max-w-lg mx-auto">
            Files, corporate actions and edits wait here until you approve them.
          </p>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-y-8 lg:grid-cols-[min(36%,26rem)_minmax(0,1fr)]">
          {/* Queue list */}
          <div ref={listRef} className="rv-list min-w-0 content-start gap-y-6 lg:pr-4">
            <h2 className="sr-only">Requests</h2>
            <section aria-label="Pending review items" className="gap-y-1.5">
              <div className="rv-list-full px-3">
                <PartHeading>Pending ({pendingItems.length})</PartHeading>
              </div>
              {pendingItems.length > 0 && (
                <ul>
                {pendingItems.map((it) => {
                  const own = splitOwnTitle(it);
                  const title = appText(it.title, it.change_set_kind, privacy);
                  return (
                    <RequestRow
                      key={it.id}
                      id={it.id}
                      icon={<RequestIcon item={it} />}
                      name={own?.company ?? title}
                      fullName={title}
                      selected={selectedId === it.id && (!oneAtATime || opened)}
                      onSelect={() => selectItem(it.id)}
                      meta={
                        <>
                          {own
                            ? `${own.action} · ${own.day}`
                            : [
                                // "2 edits" already says the kind.
                                it.change_set_kind !== "transaction" && requestKind(it),
                                it.summary,
                                it.producer_label,
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                          {it.needs_details && <span className="text-warning"> · Needs details</span>}
                          {it.inferred_from_prices && (
                            <span className="text-warning"> · Inferred from prices</span>
                          )}
                        </>
                      }
                    />
                  );
                })}
                </ul>
              )}
            </section>

            {resolvedItems.length > 0 && (
              <section aria-label="Resolved review items" className="gap-y-1.5">
                <div className="rv-list-full px-3">
                  <PartHeading>Resolved ({resolvedItems.length})</PartHeading>
                </div>
                <ul>
                  {resolvedItems.map((it) => {
                    const own = splitOwnTitle(it);
                    const title = appText(it.title, it.change_set_kind, privacy);
                    return (
                      <RequestRow
                        key={it.id}
                        id={it.id}
                        icon={<RequestIcon item={it} />}
                        name={own ? `${own.company} · ${own.action}` : title}
                        fullName={`${title} · ${requestKind(it)} from ${it.producer_label}, ${dayAndTime(it.resolved_at || it.updated_at)}`}
                        selected={selectedId === it.id && (!oneAtATime || opened)}
                        onSelect={() => selectItem(it.id)}
                        settled={`${outcome(it)} ${settledDay(it)}`}
                      />
                    );
                  })}
                </ul>
              </section>
            )}
          </div>

          <RequestPane
            overList={oneAtATime}
            open={opened}
            title={place > 0 ? `Request ${place} of ${pendingItems.length}` : "Resolved request"}
            onClose={closeRequest}
            onDiscard={forgetTypedPassword}
            footer={
              arrived && (
                <>
                  {messages}
                  {actions}
                </>
              )
            }
            onClick={rememberWhereFrom}
            paneRef={detailRef}
          >
            {oneAtATime && !arrived ? (
              typeof error === "string" ? messages : <p className="rv-late text-base text-ink-muted">Loading…</p>
            ) : !detail ? null : (
              <div
                ref={sheetRef}
                className="rv-sheet content-start"
                style={computing ? { minHeight: heldHeight.current } : undefined}
              >
                <header className="rv-part rv-head">
                    <span className="rv-head-icon-slot">
                      <RequestIcon item={detail} />
                    </span>
                    <div className="rv-head-main">
                      <RequestTitle fit={!overList}>
                        <HoldingLink instrumentId={ownTitle && holdingId}>{detailTitle}</HoldingLink>
                      </RequestTitle>
                      <p className="rv-head-kind text-md">
                        {ownTitle
                          ? `${ownTitle.action} · ${ownTitle.day}`
                          : stmtPrev && stmtPrev.source_kind !== "statement_v1"
                            ? sourceKindLabel(stmtPrev.source_kind)
                            : requestKind(detail)}
                      </p>
                      <p className="rv-head-source text-sm text-balance text-ink-muted">
                        {detail.producer.startsWith("builtin:")
                          ? "Found by Chavanni"
                          : `From ${detail.producer_label}`}{" "}
                        on {dayAndTime(detail.created_at)}
                        {detail.source_count > 1 && ` · ${detail.source_count} submissions merged`}
                        {detail.state !== "pending" && (
                          <span className="text-ink">
                            {" · "}
                            {outcome(detail)} on {dayAndTime(detail.resolved_at || detail.updated_at)}
                          </span>
                        )}
                        {detail.transcribed_by_agent && (
                          <>
                            {" · "}
                            <Bot className="mr-1 inline size-3.5 align-text-bottom text-warning" aria-hidden="true" />
                            <span className="text-warning">Transcribed by an agent</span>
                          </>
                        )}
                        {detail.inferred_from_prices && (
                          <>
                            {" · "}
                            <span className="text-warning">Inferred from prices</span>
                          </>
                        )}
                      </p>
                      {!overList && actions}
                    </div>
                </header>

                {staleMessage && (
                  <div
                    role="alert"
                    className="rounded-box bg-warning-soft px-4 py-3 text-base flex flex-wrap items-center justify-between gap-2"
                  >
                    <span className="flex items-center gap-2 text-warning">
                      <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />
                      <span>{staleMessage}</span>
                    </span>
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => void refreshPreview()}
                    >
                      Refresh preview
                    </Button>
                  </div>
                )}

                {detail.out_of_scope_pan && (
                  <div
                    role="status"
                    className="rounded-box bg-warning-soft px-4 py-3 text-base flex items-start gap-2"
                  >
                    <AlertTriangle className="w-4 h-4 text-warning shrink-0 mt-0.5" aria-hidden="true" />
                    <span>
                      <strong>Out-of-scope PAN:</strong> this statement includes a PAN outside the
                      submitting token&apos;s read scope. Confirm the account owner below before
                      approving.
                    </span>
                  </div>
                )}

                {detail.needs_details && (
                  <div
                    role="status"
                    className="flex items-start gap-3 rounded-box bg-warning-soft px-4 py-3 text-base"
                  >
                    <AlertTriangle
                      className="mt-0.5 size-4 shrink-0 text-warning"
                      aria-hidden="true"
                    />
                    <div className="space-y-1">
                      {purposeText && !guidance.includes(purposeText) && (
                        <div className="font-semibold">{purposeText}</div>
                      )}
                      <p>{guidance}</p>
                    </div>
                  </div>
                )}

                {(() => {
                  const selectedOptId = String(
                    ownerChoices.selected_option_id || detail.options?.[0]?.id || ""
                  );
                  const selectedOpt = (detail.options ?? []).find((o) => o.id === selectedOptId);
                  const activeWarnings = selectedOpt
                    ? selectedOpt.warnings ?? []
                    : detail.proposal_warnings ?? [];
                  if (activeWarnings.length === 0) return null;
                  return (
                    <div
                      role="alert"
                      className="rounded-box bg-warning-soft px-4 py-3 text-base space-y-1"
                    >
                      {activeWarnings.map((w, idx) => (
                        <div key={idx} className="flex items-start gap-2">
                          <AlertTriangle
                            className="w-4 h-4 text-warning shrink-0 mt-0.5"
                            aria-hidden="true"
                          />
                          <span>{w}</span>
                        </div>
                      ))}
                    </div>
                  );
                })()}

                {computing && (
                  <p className="rv-late text-base text-ink-muted">Computing preview…</p>
                )}

                {/* Change-set options & evidence */}
                {detail.kind === "change_set" && (detail.options?.length ?? 0) > 1 && (
                  <fieldset className="space-y-2">
                    <legend className="mb-2">
                      <PartHeading>Choose which proposal to apply</PartHeading>
                    </legend>
                    {(detail.options ?? []).map((opt) => {
                      const selected =
                        String(ownerChoices.selected_option_id || detail.options?.[0]?.id) ===
                        opt.id;
                      return (
                        <label
                          key={opt.id}
                          className={`flex items-start gap-2.5 p-2 rounded-box border cursor-pointer ${
                            selected
                              ? "border-accent bg-accent-soft"
                              : "border-rule"
                          }`}
                        >
                          <input
                            type="radio"
                            name={`review-option-${detail.id}`}
                            checked={selected}
                            disabled={detail.state !== "pending"}
                            onChange={() => {
                              const next = { ...ownerChoices, selected_option_id: opt.id };
                              setOwnerChoices(next);
                              if (detail.state === "pending") {
                                void refreshPreview(next);
                              }
                            }}
                            className="mt-0.5 accent-accent"
                          />
                          <div className="min-w-0 text-sm">
                            <div className="flex flex-wrap items-center gap-1.5 font-semibold">
                              <span className="min-w-0 wrap-anywhere">{appText(opt.label, detail.change_set_kind, privacy)}</span>
                              {opt.inferred_from_prices && !(detail.options ?? []).every((o) => o.inferred_from_prices) && (
                                <Badge tone="warning">
                                  Inferred from prices
                                </Badge>
                              )}
                            </div>
                            {opt.producer_label && opt.producer_label !== detail.producer_label && (
                              <div className="text-xs text-ink-muted">
                                Proposed by {opt.producer_label}
                              </div>
                            )}
                          </div>
                        </label>
                      );
                    })}
                  </fieldset>
                )}

                {/* Resolved summary for transaction change sets */}
                {detail.state !== "pending" &&
                  detail.kind === "change_set" &&
                  detail.change_set_kind === "transaction" &&
                  detail.applied_result && (
                    <p className="text-md">
                      Edited {String(detail.applied_result.edited_count ?? 0)} · Deleted{" "}
                      {String(detail.applied_result.deleted_count ?? 0)} · Skipped{" "}
                      {String(detail.applied_result.skipped_count ?? 0)}
                    </p>
                  )}

                {/* Change-set preview */}
                {csPrev && (
                  <div className="rv-part rv-stack">
                    {(csPrev.warnings ?? []).length > 0 && (
                      <div className="rounded-box bg-warning-soft px-4 py-3 text-base space-y-1">
                        {(csPrev.warnings ?? []).map((w, i) => (
                          <p key={i}>{w}</p>
                        ))}
                      </div>
                    )}
                    {(csPrev.blocking_errors ?? []).length > 0 && (
                      <div
                        role="alert"
                        className="rounded-box bg-loss-soft px-4 py-3 text-base text-loss space-y-1"
                      >
                        {(csPrev.blocking_errors ?? []).map((e, i) => (
                          <p key={i}>{e}</p>
                        ))}
                      </div>
                    )}

                    {/* Shortfall warning banner + explicit consent */}
                    {csPrev.requires_shortfall_confirmation && (
                      <div
                        role="alert"
                        className="rounded-box bg-warning-soft px-4 py-3 text-base space-y-2"
                      >
                        <div className="flex items-start gap-2 text-warning">
                          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                          <span>
                            {csPrev.shortfall_message ||
                              "Approving this creates a unit shortfall on one or more disposals."}
                          </span>
                        </div>
                        {(csPrev.shortfalls ?? []).length > 0 && (
                          <ul className="pl-6 list-disc text-sm space-y-0.5">
                            {(csPrev.shortfalls ?? []).map((sf, idx) => (
                              <li key={idx}>
                                {formatDayMonth(sf.trade_date)} · {sf.instrument_name} ({sf.account_label}):{" "}
                                <span className="font-mono-code font-semibold">
                                  {sf.units_short}
                                </span>{" "}
                                units short
                              </li>
                            ))}
                          </ul>
                        )}
                        <label className="flex items-center gap-2 pt-1.5 cursor-pointer font-semibold">
                          <Checkbox
                            checked={Boolean(ownerChoices.confirm_shortfall)}
                            disabled={busyAction !== null}
                            onCheckedChange={(checked) => {
                              const nextChoices: Record<string, unknown> = {
                                ...ownerChoices,
                                confirm_shortfall: checked,
                                confirmed_shortfalls_signature: checked
                                  ? csPrev.shortfalls_signature || ""
                                  : "",
                              };
                              setOwnerChoices(nextChoices);
                              void refreshPreview(nextChoices);
                            }}
                          />
                          <span>Confirm unit shortfall and approve anyway</span>
                        </label>
                      </div>
                    )}

                    {/* Transaction change-set sections (Proposed edits & Proposed deletions) */}
                    {isTxnChangeSet ? (
                      <div className="rv-part rv-stack">
                        {sharedReason && <p className="text-md">{reasonLine(sharedReason)}</p>}
                        {selectedStaleCount > 0 && (
                          <div className="flex flex-wrap items-center justify-between gap-2 rounded-box bg-warning-soft px-4 py-3 text-base">
                            <span>
                              {selectedStaleCount} selected transaction
                              {selectedStaleCount === 1 ? "" : "s"} changed since proposed.
                            </span>
                            <Button
                              size="sm"
                              disabled={busyAction !== null}
                              onClick={untickAllStaleRows}
                            >
                              Untick all changed rows
                            </Button>
                          </div>
                        )}

                        {editOps.length > 0 && (
                          <section className="rv-part" aria-label="Proposed edits">
                            <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                              <PartHeading>Proposed edits ({editOps.length})</PartHeading>
                              {oneOwner && (
                                <span className="text-sm">
                                  <span className="text-ink-muted">Owner </span>
                                  <PanText pan={oneOwner} privacy={privacy} />
                                </span>
                              )}
                            </div>
                            <ul className="rv-part">
                              {editOps.map((op) => {
                                const checked = !excludedSet.has(op.index);
                                const badge = opStatusBadge(op.status, !checked);
                                const { name, meta } = describeOp(op);
                                return (
                                  <FigureRow
                                    key={op.index}
                                    off={!checked}
                                    tick={
                                      <Checkbox
                                        aria-label={`Include edit for transaction #${op.event_id}`}
                                        checked={checked}
                                        disabled={detail.state !== "pending" || busyAction !== null}
                                        onCheckedChange={() => toggleOpIndex(op)}
                                      />
                                    }
                                    name={
                                      <>
                                        {name}
                                        {op.status !== "ready" && (
                                          <Badge tone={badge.tone} className="ml-2">
                                            {badge.label}
                                          </Badge>
                                        )}
                                      </>
                                    }
                                    meta={meta}
                                    changes={(op.field_diffs ?? []).map((d) => ({
                                            field: d.field,
                                            before: rowValue(op, d.field, d.before, privacy),
                                            after: rowValue(op, d.field, d.after, privacy),
                                            derived: d.derived,
                                          }))}
                                  >
                                    {op.reason && !sharedReason && (
                                      <p>{reasonLine(op.reason)}</p>
                                    )}
                                    {op.status !== "ready" && op.status !== "skipped" && (
                                      <p className="text-loss">{op.message}</p>
                                    )}
                                  </FigureRow>
                                );
                              })}
                            </ul>
                          </section>
                        )}

                        {deleteOps.length > 0 && (
                          <section className="rv-part" aria-label="Proposed deletions">
                            <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                              <PartHeading tone="loss">Proposed deletions ({deleteOps.length})</PartHeading>
                              {oneOwner && editOps.length === 0 && (
                                <span className="text-sm">
                                  <span className="text-ink-muted">Owner </span>
                                  <PanText pan={oneOwner} privacy={privacy} />
                                </span>
                              )}
                            </div>
                            <ul className="rv-part">
                              {deleteOps.map((op) => {
                                const checked = !excludedSet.has(op.index);
                                const badge = opStatusBadge(op.status, !checked);
                                const cur = op.current_values as Record<string, unknown> | null;
                                const { name, meta } = describeOp(op);
                                return (
                                  <FigureRow
                                    key={op.index}
                                    off={!checked}
                                    tick={
                                      <Checkbox
                                        aria-label={`Include deletion for transaction #${op.event_id}`}
                                        checked={checked}
                                        disabled={detail.state !== "pending" || busyAction !== null}
                                        onCheckedChange={() => toggleOpIndex(op)}
                                      />
                                    }
                                    name={
                                      <>
                                        {name}
                                        {op.status !== "ready" && (
                                          <Badge tone={badge.tone} className="ml-2">
                                            {badge.label}
                                          </Badge>
                                        )}
                                      </>
                                    }
                                    meta={meta}
                                    figures={
                                      cur && (
                                        <div className="text-right tabular-nums">
                                          <div className="text-md font-semibold">
                                            Amount: {rowValue(op, "amount", cur.amount, privacy)}
                                          </div>
                                          <div className="text-sm text-ink-muted">
                                            Qty: {rowValue(op, "quantity", cur.quantity, privacy)} · Price:{" "}
                                            {rowValue(op, "price", cur.price, privacy)}
                                            {Number(cur.fees) !== 0 &&
                                              ` · Fees: ${rowValue(op, "fees", cur.fees, privacy)}`}
                                          </div>
                                        </div>
                                      )
                                    }
                                  >
                                    {(op.linked_event_ids ?? []).length > 0 && (
                                      <p className="text-warning">
                                        {op.linked_group_id?.startsWith("rsu:")
                                          ? "Linked RSU cover sale: also deletes cover sale "
                                          : "Linked NPS scheme change: also deletes leg "}
                                        {(op.linked_event_ids ?? []).map((id, i) => (
                                          <React.Fragment key={id}>
                                            {i > 0 && ", "}
                                            <HoldingLink instrumentId={linkedHolding(op, id)} eventId={id}>
                                              #{id}
                                            </HoldingLink>
                                          </React.Fragment>
                                        ))}
                                        .
                                      </p>
                                    )}
                                    {op.reason && !sharedReason && (
                                      <p>{reasonLine(op.reason)}</p>
                                    )}
                                    {op.status !== "ready" && op.status !== "skipped" && (
                                      <p className="text-loss">{op.message}</p>
                                    )}
                                  </FigureRow>
                                );
                              })}
                            </ul>
                          </section>
                        )}

                      </div>
                    ) : (
                      shownOps.length > 0 && (
                        <section className="rv-part">
                          <PartHeading>Proposed operations ({csOps.length})</PartHeading>
                          <ul className="rv-part">
                            {shownOps.map((op) => (
                              <li key={op.index} className="py-3">
                                <div className="text-md">{op.description}</div>
                                {op.status !== "ready" && (
                                  <div className="text-sm text-loss">{op.message}</div>
                                )}
                              </li>
                            ))}
                          </ul>
                        </section>
                      )
                    )}

                    {(csPrev.account_impacts ?? []).length > 0 && (
                      <section className="rv-part">
                        <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                          <PartHeading>
                            {detail.needs_details
                              ? "What you hold now"
                              : isTxnChangeSet
                                ? "In your holdings"
                                : "What changes"}
                          </PartHeading>
                          {csPrev.as_of !== todayIst() && (
                            <span className="text-xs text-ink-muted">
                              As of {formatDayMonth(csPrev.as_of)}
                            </span>
                          )}
                        </div>
                        <HoldingImpactList
                          impacts={csPrev.account_impacts ?? []}
                          privacy={privacy}
                          currentOnly={detail.needs_details}
                          namedAbove={ownTitle?.company}
                          saidAbove={shownOps.map((op) => op.description).join(" ")}
                        />
                      </section>
                    )}

                    {csPrev.overall_impact && (
                      <TotalsImpact
                        impact={csPrev.overall_impact}
                        accounts={csPrev.account_impacts}
                        privacy={privacy}
                      />
                    )}

                    {/* With one year, the totals above are already that year's. */}
                    {gainsYears.length === 1 && (
                      <p className="text-sm text-ink-muted">
                        Gains and tax are for FY <span>{gainsYears[0].fy}</span>, owner{" "}
                        <PanText pan={gainsYears[0].owner_pan_masked} privacy={privacy} />
                      </p>
                    )}
                    {gainsYears.length > 1 && (
                      <section className="rv-part">
                        <PartHeading>Realized gains &amp; estimated tax impact</PartHeading>
                        <ul className="rv-part">
                          {gainsYears.map((gi) => (
                            <FigureRow
                              key={`${gi.fy}-${gi.owner_pan_masked}`}
                              name={`FY ${gi.fy}`}
                              meta={<PanText pan={gi.owner_pan_masked} privacy={privacy} />}
                              figures={
                                <dl className="flex flex-wrap justify-end gap-x-8 gap-y-2 text-right text-md tabular-nums">
                                  <div>
                                    <dt className="text-xs text-ink-muted">Realized gains</dt>
                                    <dd>
                                      <BeforeAfter
                                        money
                                        before={gi.before_realized_gain}
                                        after={gi.after_realized_gain}
                                        delta={gi.delta_realized_gain}
                                        privacy={privacy}
                                      />
                                    </dd>
                                  </div>
                                  <div>
                                    <dt className="text-xs text-ink-muted">Estimated tax</dt>
                                    <dd>
                                      <BeforeAfter
                                        money
                                        before={gi.before_estimated_tax}
                                        after={gi.after_estimated_tax}
                                        delta={gi.delta_estimated_tax}
                                        privacy={privacy}
                                      />
                                    </dd>
                                  </div>
                                </dl>
                              }
                            />
                          ))}
                        </ul>
                      </section>
                    )}
                  </div>
                )}

                {!computing && detail.kind === "change_set" && (detail.evidence?.length ?? 0) > 0 && (
                  <section className="space-y-1.5">
                    <PartHeading>Evidence</PartHeading>
                    <ul className="space-y-1.5 text-base">
                      {(detail.evidence ?? []).map((ev, idx) => (
                        <li key={idx} className="wrap-anywhere">
                          {ev.url ? (
                            <WebLink href={ev.url}>
                              {appText(ev.source, detail.change_set_kind, privacy)}
                            </WebLink>
                          ) : (
                            <span>{appText(ev.source, detail.change_set_kind, privacy)}</span>
                          )}
                          {ev.quote && (
                            <q className="ml-2 text-ink-muted">
                              {privacy ? (
                                appText(ev.quote, detail.change_set_kind, privacy)
                              ) : (
                                <TextWithLinks text={ev.quote} />
                              )}
                            </q>
                          )}
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                {/* Statement preview */}
                {detail.kind === "statement" &&
                  (detail.auto_apply_reasons ?? []).length > 0 && (
                    <div
                      role="note"
                      className="rounded-box bg-warning-soft px-4 py-3 text-base space-y-1"
                    >
                      <div className="font-semibold">Waited for manual review:</div>
                      <ul className="list-disc pl-4 space-y-0.5">
                        {(detail.auto_apply_reasons ?? []).map((reason, idx) => (
                          <li key={idx}>{reason}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                {detail.kind === "statement" && detail.state === "pending" && passwordRequired && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void refreshPreview(ownerChoices, pdfPassword);
                    }}
                    className="space-y-2 text-sm"
                  >
                    <div className="font-semibold">This PDF is password-protected</div>
                    <p className="text-ink-muted">
                      Enter the statement password to preview and approve it (never saved to disk).
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                      <Input
                        size="sm"
                        type="password"
                        value={pdfPassword}
                        onChange={(e) => setPdfPassword(e.target.value)}
                        placeholder="Statement PDF password"
                        aria-label="Statement PDF password"
                        className="flex-1 !min-w-[200px]"
                      />
                      <Button
                        variant="primary"
                        size="sm"
                        type="submit"
                        disabled={!pdfPassword || busyAction !== null}
                      >
                        Unlock &amp; preview
                      </Button>
                    </div>
                  </form>
                )}

                {detail.storage === "file" &&
                  detail.state === "pending" &&
                  !preview &&
                  !loadingDetail &&
                  !passwordRequired && (
                    <div className="space-y-2 text-sm">
                      <p>{columnsMessage ?? "Download the file to check what is in it."}</p>
                      <div className="flex flex-wrap items-center gap-2">
                        {columnsMessage !== null && onOpenInImport && (
                          <Button
                            variant="primary"
                            disabled={busyAction !== null || importBusy}
                            onClick={() =>
                              void withWaitingFile("open", (blob, name) =>
                                // A fixed date, so opening it twice doesn't queue it twice.
                                onOpenInImport(new File([blob], name, { lastModified: 0 }))
                              )
                            }
                          >
                            {busyAction === "open" ? "Opening…" : "Match columns in Import"}
                          </Button>
                        )}
                        <Button
                          icon={<Download />}
                          disabled={busyAction !== null}
                          onClick={() => void withWaitingFile("download", downloadBlob)}
                        >
                          Download file
                        </Button>
                      </div>
                    </div>
                  )}

                {stmtPrev && (
                  <div className="rv-part rv-stack">
                    {stmtWarnings.length > 0 && (
                      <div className="space-y-1 rounded-box bg-warning-soft px-4 py-3 text-base">
                        {stmtWarnings.map((w, i) => (
                          <p key={i}>{privacy ? maskInrText(w) : w}</p>
                        ))}
                      </div>
                    )}

                    {(stmtPrev.unconfirmed_accounts ?? []).some(
                      (u) => u.pan_required || Boolean(panConfirmations[u.account_key])
                    ) && (
                      <div className="space-y-2">
                        <PartHeading>Confirm account owners</PartHeading>
                        {(stmtPrev.unconfirmed_accounts ?? [])
                          .filter(
                            (u) => u.pan_required || Boolean(panConfirmations[u.account_key])
                          )
                          .map((u) => (
                            <div
                              key={u.account_key}
                              className="flex flex-wrap items-center justify-between gap-2 text-sm"
                            >
                              <div>
                                <div>
                                  <strong>{accountLabel(u.institution, u.external_id)}</strong>
                                </div>
                                {u.pan_required_message && (
                                  <div className="text-xs text-ink-muted">
                                    {u.pan_required_message}
                                  </div>
                                )}
                              </div>
                              <NativeSelect
                                size="sm"
                                fullWidth={false}
                                aria-label={`PAN for ${u.institution} ${u.external_id}`}
                                value={panConfirmations[u.account_key] || ""}
                                onChange={(e) => {
                                  const nextConf = {
                                    ...panConfirmations,
                                    [u.account_key]: e.target.value,
                                  };
                                  const nextChoices = {
                                    ...ownerChoices,
                                    pan_confirmations: nextConf,
                                  };
                                  setOwnerChoices(nextChoices);
                                  void refreshPreview(nextChoices);
                                }}
                              >
                                <option value="">Choose PAN…</option>
                                {pans.map((p) => (
                                  <option key={p.pan_id} value={p.pan}>
                                    {maskPanText(p.label)} ({maskPan(p.pan)})
                                  </option>
                                ))}
                              </NativeSelect>
                            </div>
                          ))}
                      </div>
                    )}

                    {(stmtPrev.depository_groups ?? []).some(
                      (g) => g.needs_answer || Boolean(depositoryAnswers[g.group_key])
                    ) && (
                      <div className="space-y-2">
                        <PartHeading>Depository settlement questions</PartHeading>
                        {(stmtPrev.depository_groups ?? [])
                          .filter((g) => g.needs_answer || Boolean(depositoryAnswers[g.group_key]))
                          .map((g) => (
                            <div
                              key={g.group_key}
                              className="flex flex-wrap items-center justify-between gap-2 text-sm"
                            >
                              <div>
                                <div>{g.instrument_name}</div>
                                {g.question_prompt && (
                                  <div className="text-xs text-ink-muted">
                                    {g.question_prompt}
                                  </div>
                                )}
                              </div>
                              <NativeSelect
                                size="sm"
                                fullWidth={false}
                                aria-label={`Depository answer for ${g.instrument_name}`}
                                value={depositoryAnswers[g.group_key] || ""}
                                onChange={(e) => {
                                  const nextAns = {
                                    ...depositoryAnswers,
                                    [g.group_key]: e.target.value,
                                  };
                                  const nextChoices = {
                                    ...ownerChoices,
                                    depository_answers: nextAns,
                                  };
                                  setOwnerChoices(nextChoices);
                                  void refreshPreview(nextChoices);
                                }}
                              >
                                <option value="">Choose…</option>
                                <option value="add">Add units ({g.add_units})</option>
                                <option value="skip">Skip ({g.skip_units})</option>
                              </NativeSelect>
                            </div>
                          ))}
                      </div>
                    )}

                    {(stmtPrev.instrument_questions ?? []).length > 0 && (
                      <div className="space-y-2.5">
                        <PartHeading>Confirm matching shares</PartHeading>
                        {(stmtPrev.instrument_questions ?? []).map((q) => {
                          const chosen = instrumentAnswers[q.instrument_key] || "";
                          const candidateList =
                            (q.candidates?.length ?? 0) > 0
                              ? q.candidates!
                              : q.candidate_instrument_id != null && q.candidate_name
                                ? [
                                    {
                                      instrument_id: q.candidate_instrument_id,
                                      name: q.candidate_name,
                                      ticker: q.ticker ?? null,
                                      isin: q.candidate_isin ?? null,
                                      exchange: q.candidate_exchange ?? null,
                                      currency: "INR",
                                    },
                                  ]
                                : [];
                          return (
                            <div
                              key={q.instrument_key}
                              className="flex flex-wrap items-center justify-between gap-2 text-sm"
                            >
                              <div>
                                <div>
                                  {q.ticker || q.incoming_name} ({q.row_count} row
                                  {q.row_count === 1 ? "" : "s"})
                                </div>
                                <div className="text-xs text-ink-muted">{q.prompt}</div>
                              </div>
                              <div className="flex flex-wrap items-center gap-2">
                                {candidateList.map((cand) => {
                                  const useVal = `use_existing:${cand.instrument_id}`;
                                  return (
                                    <Button
                                      key={cand.instrument_id}
                                      size="sm"
                                      variant={chosen === useVal ? "primary" : "secondary"}
                                      aria-pressed={chosen === useVal}
                                      onClick={() => {
                                        const nextAns = {
                                          ...instrumentAnswers,
                                          [q.instrument_key]: useVal,
                                        };
                                        const nextChoices = {
                                          ...ownerChoices,
                                          instrument_answers: nextAns,
                                        };
                                        setOwnerChoices(nextChoices);
                                        void refreshPreview(nextChoices);
                                      }}
                                    >
                                      Use{" "}
                                      {q.question_kind === "company_name_matches_foreign_share" &&
                                      cand.ticker &&
                                      cand.ticker !== cand.name
                                        ? `${cand.ticker} (${cand.name})`
                                        : cand.name}
                                    </Button>
                                  );
                                })}
                                <Button
                                  size="sm"
                                  variant={chosen === "different_share" ? "primary" : "secondary"}
                                  aria-pressed={chosen === "different_share"}
                                  onClick={() => {
                                    const nextAns = {
                                      ...instrumentAnswers,
                                      [q.instrument_key]: "different_share",
                                    };
                                    const nextChoices = {
                                      ...ownerChoices,
                                      instrument_answers: nextAns,
                                    };
                                    setOwnerChoices(nextChoices);
                                    void refreshPreview(nextChoices);
                                  }}
                                >
                                  Different share
                                </Button>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {stmtPrev.foreign_isin_rupee_confirmation_needed && (
                      <div className="space-y-1.5">
                        <div className="text-xs text-ink-muted">
                          Non-Indian ISIN holdings in this file (
                          {(stmtPrev.foreign_isin_instruments ?? []).join(", ")}) have no currency
                          column, so they will be saved as rupees (₹). To record them in USD,
                          import them with a currency column in a Chavanni CSV.
                        </div>
                        <Checkbox
                          checked={confirmForeignRupees}
                          onCheckedChange={(checked) => {
                            const nextChoices = {
                              ...ownerChoices,
                              confirm_foreign_isin_rupees: Boolean(checked),
                            };
                            setOwnerChoices(nextChoices);
                            void refreshPreview(nextChoices);
                          }}
                          label="I confirm these amounts are in rupees (₹)"
                        />
                      </div>
                    )}

                    <section className="rv-part">
                      <PartHeading tone="lead">
                        {/* Counts the file's new rows. Conflicts can be saved too, if the owner says so. */}
                        {stmtPrev.new_count === 0 ? "No" : stmtPrev.new_count} new transaction
                        {stmtPrev.new_count === 1 ? "" : "s"}
                        {accountInHeading && ` for ${[...stmtAccounts][0]}`}
                        {stmtCounts.length > 0 && (
                          <span className="text-ink-muted"> · {stmtCounts.join(" · ")}</span>
                        )}
                      </PartHeading>
                      <ul className="rv-part">
                        {shownRows.map((ev) => (
                          <FigureRow
                            key={ev.row_index}
                            name={
                              <>
                                {ev.instrument_name || eventTypeLabel(ev.event_type)}
                                {(ev.status !== "new" || stmtCounts.length > 0) && (
                                  <Badge
                                    tone={
                                      ev.status === "conflict"
                                        ? "warning"
                                        : ev.status === "new"
                                          ? "gain"
                                          : "neutral"
                                    }
                                    className="ml-2 capitalize"
                                  >
                                    {ev.status}
                                  </Badge>
                                )}
                              </>
                            }
                            meta={
                              <>
                                {ev.instrument_name && `${eventTypeLabel(ev.event_type)} on `}
                                {formatDayMonth(ev.trade_date)}
                                {!accountInHeading && ` · ${ev.account_label}`}
                                {ev.isin && (
                                  <>
                                    {" · "}
                                    <span className="font-mono-code">{ev.isin}</span>
                                  </>
                                )}
                              </>
                            }
                            figures={
                              <div className="flex flex-col items-end tabular-nums">
                                {hasUnits(ev) && (
                                  <span className="text-md font-semibold">
                                    {signByRow.get(ev.row_index)}
                                    {unitsText(ev.quantity)}
                                  </span>
                                )}
                                <span
                                  className={
                                    hasUnits(ev)
                                      ? "text-sm text-ink-muted"
                                      : "text-md font-semibold"
                                  }
                                >
                                  <Money
                                    value={ev.amount}
                                    privacy={privacy}
                                    decimals={2}
                                    currency={ev.currency}
                                  />
                                </span>
                                  {ev.currency && ev.currency !== "INR" && (
                                    <span className="text-xs text-ink-muted whitespace-nowrap">
                                      {ev.inr_amount !== null &&
                                      ev.inr_amount !== undefined &&
                                      ev.fx_rate &&
                                      ev.fx_date ? (
                                        <>
                                          <Money
                                            value={ev.inr_amount}
                                            privacy={privacy}
                                            decimals={2}
                                            currency="INR"
                                          />{" "}
                                          (@ ₹{Number(ev.fx_rate).toFixed(2)}, {ev.fx_date})
                                        </>
                                      ) : ev.fx_not_fetched ? (
                                        "Rate not fetched yet"
                                      ) : ev.fx_missing_date ? (
                                        `No rate for ${ev.fx_missing_date}`
                                      ) : null}
                                    </span>
                                  )}
                                  {ev.tds && (
                                    <span className="text-xs text-ink-muted whitespace-nowrap">
                                      TDS: <Money value={ev.tds} privacy={privacy} decimals={2} />
                                    </span>
                                  )}
                                  {ev.foreign_tax_withheld && (
                                    <span className="text-xs text-ink-muted whitespace-nowrap">
                                      Tax withheld:{" "}
                                      <Money
                                        value={ev.foreign_tax_withheld}
                                        privacy={privacy}
                                        decimals={2}
                                        currency={ev.currency}
                                      />
                                      {ev.dividend_tax_country
                                        ? ` (${ev.dividend_tax_country})`
                                        : ""}
                                    </span>
                                  )}
                              </div>
                            }
                          >
                        {ev.status === "conflict" && (
                          <NativeSelect
                            size="sm"
                            fullWidth={false}
                            aria-label={`Conflict resolution for row ${ev.row_index}`}
                            value={conflictResolutions[String(ev.row_index)] || "skip"}
                            onChange={(e) => {
                              const nextRes = {
                                ...conflictResolutions,
                                [String(ev.row_index)]: e.target.value,
                              };
                              const nextChoices = {
                                ...ownerChoices,
                                conflict_resolutions: nextRes,
                              };
                              setOwnerChoices(nextChoices);
                              void refreshPreview(nextChoices);
                            }}
                          >
                            <option value="skip">Skip</option>
                            {ev.conflicting_event_id !== null &&
                              ev.conflicting_event_id !== undefined && (
                                <option value="replace_existing">Replace existing</option>
                              )}
                            <option value="keep_both">Keep both</option>
                          </NativeSelect>
                        )}
                          </FigureRow>
                        ))}
                      </ul>
                      {stmtRows.length > shownRows.length && (
                        <p className="text-sm text-ink-muted">
                          The first {shownRows.length} of {stmtRows.length} rows.
                        </p>
                      )}
                    </section>

                    {stmtNotes.length > 0 && (
                      <section className="space-y-1.5">
                        <PartHeading>In your holdings</PartHeading>
                        {stmtNotes.map((note, i) => (
                          <p key={i} className="text-base">
                            {(privacy ? maskInrText(note) : note)}
                          </p>
                        ))}
                      </section>
                    )}
                  </div>
                )}
              </div>
            )}
          </RequestPane>
        </div>
      )}
    </div>
  );
};

export default InboxReviewTab;
