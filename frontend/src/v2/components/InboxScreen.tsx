import React from "react";
import type { components } from "../../api/schema";
import { InboxPage } from "../adapted/pages/InboxPage";
import { apiJson } from "../../lib/api";

type ImportPreviewResponse = components["schemas"]["ImportPreviewResponse"];
type LostEditDto = components["schemas"]["LostEditDto"];
type ReverseImportDto = components["schemas"]["ReverseImportDto"];

type Asks =
  | "onReviewMutated"
  | "onPreview"
  | "onRereadImport"
  | "onCommit"
  | "onBatchComplete"
  | "onEditsLostByReverse"
  | "onReverseImport"
  | "onRunJob";

/**
 * The Inbox and the import with what they ask of the server, which upstream has in App.tsx. Here it
 * loads with the page, not with the first one.
 */
export const InboxScreen: React.FC<
  Omit<React.ComponentProps<typeof InboxPage>, Asks> & {
    refreshAfterWrite: () => Promise<void>;
    /** A sync job was run from here. */
    onJobRun: () => void;
  }
> = ({ refreshAfterWrite, onJobRun, ...page }) => (
  <InboxPage
    {...page}
    onReviewMutated={async () => {
      await refreshAfterWrite();
    }}
    onPreview={async (fd) =>
      apiJson<ImportPreviewResponse>("/api/imports/preview", {
        method: "POST",
        body: fd,
      })
    }
    onRereadImport={async (id, fd) =>
      apiJson<ImportPreviewResponse>(`/api/imports/${id}/reread`, {
        method: "POST",
        body: fd,
      })
    }
    onCommit={async (
      token,
      panConfirmations,
      includeConflicts,
      conflictResolutions,
      depositoryAnswers,
      accountOverrides,
      confirmLostEdits,
      skipRefresh,
      instrumentAnswers,
      confirmForeignIsinRupees
    ) => {
      const res = await apiJson<{
        already_imported: boolean;
        inserted_events: number;
        skipped_duplicates: number;
        inserted_snapshots: number;
        settled_events?: number;
        settled_stored_rows?: number;
      }>("/api/imports/commit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preview_token: token,
          pan_confirmations: panConfirmations,
          include_conflicts: includeConflicts,
          conflict_resolutions: conflictResolutions,
          depository_answers: depositoryAnswers,
          account_overrides: accountOverrides,
          confirm_lost_edits: confirmLostEdits ?? false,
          instrument_answers: instrumentAnswers ?? {},
          confirm_foreign_isin_rupees: confirmForeignIsinRupees ?? false,
        }),
      });
      if (!skipRefresh) {
        await refreshAfterWrite();
      }
      return res;
    }}
    onBatchComplete={async () => {
      await refreshAfterWrite();
    }}
    onEditsLostByReverse={(id) =>
      apiJson<LostEditDto[]>(`/api/imports/${id}/lost-edits`)
    }
    onReverseImport={async (id) => {
      const res = await apiJson<ReverseImportDto>(`/api/imports/${id}/reverse`, {
        method: "POST",
      });
      await refreshAfterWrite();
      return res;
    }}
    onRunJob={async (jobName) => {
      await apiJson(`/api/jobs/${encodeURIComponent(jobName)}/run`, { method: "POST" });
      await refreshAfterWrite();
      onJobRun();
    }}
  />
);
