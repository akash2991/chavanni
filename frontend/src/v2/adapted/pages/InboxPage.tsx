import React, { Suspense, useEffect, useState } from "react";
import { InboxStaleBanner } from "../../../components/inbox/InboxStaleBanner";
import { InboxUploadTab } from "../components/inbox/InboxUploadTab";
import { Tabs } from "../../../components/ui";
import { FilesLink } from "../../components/FilesLink";
import { useInboxImport } from "../../../hooks/useInboxImport";
import { hasUnfinishedPreview, type InboxPageProps, type InboxSubTab } from "../../../lib/inbox";

export type { InboxSubTab } from "../../../lib/inbox";

const ImportedFiles = React.lazy(() => import("../../components/files/ImportedFiles").then((m) => ({ default: m.ImportedFiles })));
const InboxReviewTab = React.lazy(() => import("../../../components/inbox/InboxReviewTab"));
const InboxAlertsTab = React.lazy(() => import("../../../components/inbox/InboxAlertsTab"));

export const InboxPage: React.FC<InboxPageProps & { ownerLabel?: string }> = ({
  ownerLabel,
  imports,
  pans,
  accounts,
  staleChips = [],
  activeSubTab,
  pendingReviewCount = 0,
  reviewQueueVersion = "",
  activeAlertCount = 0,
  alertsVersion = "",
  onChangeSubTab,
  onReviewMutated,
  onQueueStatus,
  onAlertsStatus,
  privacy,
  sampleMode = false,
  onPreview,
  onRereadImport,
  onCommit,
  onBatchComplete,
  unfinishedRef,
  onUnfinishedChange,
  onEditsLostByReverse,
  onReverseImport,
  onRunJob,
}) => {
  const s = useInboxImport({ onPreview, onRereadImport, onCommit, onBatchComplete, pans });
  const [localSubTab, setLocalSubTab] = useState<InboxSubTab>(
    pendingReviewCount > 0 ? "review" : activeAlertCount > 0 ? "alerts" : "review"
  );
  const subTab = activeSubTab ?? localSubTab;
  const setSubTab = (next: InboxSubTab) => {
    setLocalSubTab(next);
    onChangeSubTab?.(next);
  };

  const unfinished =
    s.batchItems.length > 0 ? hasUnfinishedPreview(s.batchItems) : s.files.length > 0;
  if (unfinishedRef) unfinishedRef.current = unfinished;
  // No cleanup: hiding the page must not report the work as finished.
  useEffect(() => {
    onUnfinishedChange?.(unfinished);
  }, [unfinished, onUnfinishedChange]);

  return (
    <div className="space-y-4">
      {/* The import and the files are drawn on Import & export, under that page's own heading. */}
      {(subTab === "review" || subTab === "alerts") && <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold tracking-tight">Inbox</h1>
        <Tabs
          label="Inbox views"
          value={subTab}
          onValueChange={(next) => {
            s.setError(null);
            setSubTab(next);
          }}
          items={[
            { value: "review", label: pendingReviewCount > 0 ? `To review (${pendingReviewCount})` : "To review" },
            { value: "alerts", label: activeAlertCount > 0 ? `Alerts (${activeAlertCount})` : "Alerts" },
          ]}
        />
        {/* Messages shared with the original screens still say "Inbox → History". */}
        <FilesLink tab="files">Imported files</FilesLink>
      </div>}

      <InboxStaleBanner
        staleChips={subTab === "history" ? [] : staleChips}
        subTab={subTab}
        setSubTab={setSubTab}
        onRunJob={onRunJob}
        s={s}
        sampleMode={sampleMode}
      />

      {subTab === "review" && (
        <Suspense
          fallback={
            <div className="cv-card p-6 text-base text-ink-muted">
              Loading review queue…
            </div>
          }
        >
          <InboxReviewTab
            pans={pans}
            privacy={privacy}
            reviewQueueVersion={reviewQueueVersion}
            onMutated={onReviewMutated}
            onQueueStatus={onQueueStatus}
            onOpenInImport={(file) => {
              s.addFiles([file]);
              setSubTab("upload");
              void s.handlePreview();
            }}
            importBusy={s.previewing || s.committing}
          />
        </Suspense>
      )}

      {subTab === "alerts" && (
        <Suspense
          fallback={
            <div className="cv-card p-6 text-base text-ink-muted">
              Loading alerts…
            </div>
          }
        >
          <InboxAlertsTab
            privacy={privacy}
            sampleMode={sampleMode}
            alertsVersion={alertsVersion}
            onAlertsStatus={onAlertsStatus}
          />
        </Suspense>
      )}

      {/* Half-done column matching stays, asleep, while another page or Inbox tab is open. */}
      {(subTab === "upload" || unfinished) && (
        <React.Activity mode={subTab === "upload" ? "visible" : "hidden"}>
          <InboxUploadTab s={s} pans={pans} accounts={accounts} privacy={privacy} />
        </React.Activity>
      )}

      {subTab === "history" && (
        <Suspense fallback={<div className="cv-card p-6 text-base text-ink-muted">Loading files…</div>}>
          <ImportedFiles
            s={s}
            imports={imports}
            privacy={privacy}
            ownerLabel={ownerLabel}
            onEditsLostByReverse={onEditsLostByReverse}
            onReverseImport={onReverseImport}
            onShowImport={() => setSubTab("upload")}
          />
        </Suspense>
      )}
    </div>
  );
};
