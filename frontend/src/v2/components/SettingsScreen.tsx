import React from "react";
import type { components } from "../../api/schema";
import { SettingsPage } from "../adapted/pages/SettingsPage";
import { apiJson } from "../../lib/api";
import { buttonClass } from "../../components/ui";

type PreferencesUpdateResponse = components["schemas"]["PreferencesUpdateResponse"];
type McpTokenCreatedResponse = components["schemas"]["McpTokenCreatedResponse"];
type RecoveryKeyCreatedResponse = components["schemas"]["RecoveryKeyCreatedResponse"];

type Asks =
  | "onUpdatePreferences"
  | "onCreateMcpToken"
  | "onToggleAutoApplyCas"
  | "onPauseMcpToken"
  | "onResumeMcpToken"
  | "onRevokeMcpToken"
  | "onUpsertPan"
  | "onReassignAccountPan"
  | "onSetAccountLink"
  | "onSignOutSession"
  | "onSignOutOtherSessions"
  | "onCreateRecoveryKey"
  | "onDeletePasskey"
  | "onSaveSecret"
  | "onDeleteSecret"
  | "onUpdateSchedule"
  | "onRunJob"
  | "onRestoreIgnoredInstrument"
  | "onRunBackup"
  | "onResetNotes"
  | "onRefresh";

/**
 * Settings with what it asks of the server, which upstream has in App.tsx. Here it loads with the
 * page, not with the first one.
 */
export const SettingsScreen: React.FC<
  Omit<React.ComponentProps<typeof SettingsPage>, Asks> & {
    refreshData: () => Promise<void>;
    /** A person was added or changed. */
    onPanSaved: () => void;
  }
> = ({ refreshData, onPanSaved, ...page }) => (
  <>
  <SettingsPage
    {...page}
    onRefresh={refreshData}
    onUpdatePreferences={async (prefs, confirmBackupSecondDir = false) => {
      const res = await apiJson<PreferencesUpdateResponse>("/api/settings/preferences", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preferences: prefs,
          confirm_backup_second_dir: confirmBackupSecondDir,
        }),
      });
      await refreshData();
      return res;
    }}
    onCreateMcpToken={async (label, expiresInDays, panIds, preset, autoApplyCas) => {
      const res = await apiJson<McpTokenCreatedResponse>("/api/settings/mcp-tokens", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          label,
          expires_in_days: expiresInDays,
          pan_ids: panIds,
          ...(preset ? { preset } : {}),
          auto_apply_cas: Boolean(autoApplyCas),
        }),
      });
      await refreshData();
      return res;
    }}
    onToggleAutoApplyCas={async (id, enabled) => {
      await apiJson(`/api/settings/mcp-tokens/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ auto_apply_cas: enabled }),
      });
      await refreshData();
    }}
    onPauseMcpToken={async (id) => {
      await apiJson(`/api/settings/mcp-tokens/${id}/pause`, { method: "POST" });
      await refreshData();
    }}
    onResumeMcpToken={async (id) => {
      await apiJson(`/api/settings/mcp-tokens/${id}/resume`, { method: "POST" });
      await refreshData();
    }}
    onRevokeMcpToken={async (id) => {
      await apiJson(`/api/settings/mcp-tokens/${id}`, { method: "DELETE" });
      await refreshData();
    }}
    onUpsertPan={async (pan, label, isPrimary) => {
      await apiJson("/api/settings/pans", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pan, label, is_primary: isPrimary }),
      });
      onPanSaved();
      await refreshData();
    }}
    onReassignAccountPan={async (accountId, ownerPan) => {
      await apiJson(`/api/settings/accounts/${accountId}/reassign-pan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ owner_pan: ownerPan }),
      });
      await refreshData();
    }}
    onSetAccountLink={async (accountId, holdsInAccountId, targetKind, instrumentId) => {
      await apiJson(`/api/settings/accounts/${accountId}/link`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          holds_in_account_id: holdsInAccountId,
          ...(targetKind ? { target_kind: targetKind } : {}),
          ...(instrumentId != null ? { instrument_id: instrumentId } : {}),
        }),
      });
      await refreshData();
    }}
    onSignOutSession={async (id) => {
      await apiJson(`/api/settings/sessions/${id}`, { method: "DELETE" });
      await refreshData();
    }}
    onSignOutOtherSessions={async () => {
      const res = await apiJson<{ signed_out: number }>(
        "/api/settings/sessions/sign-out-others",
        { method: "POST" }
      );
      await refreshData();
      return res.signed_out;
    }}
    onCreateRecoveryKey={async () => {
      const res = await apiJson<RecoveryKeyCreatedResponse>(
        "/api/settings/recovery-key",
        { method: "POST" }
      );
      await refreshData();
      return res;
    }}
    onDeletePasskey={async (id) => {
      const res = await apiJson<{ signed_out: number }>(
        `/api/settings/passkeys/${id}`,
        { method: "DELETE" }
      );
      await refreshData();
      return res.signed_out;
    }}
    onSaveSecret={async (name, value) => {
      await apiJson("/api/settings/secrets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, value }),
      });
      await refreshData();
    }}
    onDeleteSecret={async (name) => {
      await apiJson(`/api/settings/secrets/${encodeURIComponent(name)}`, {
        method: "DELETE",
      });
      await refreshData();
    }}
    onUpdateSchedule={async (jobName, enabled, cron) => {
      await apiJson(`/api/settings/schedules/${encodeURIComponent(jobName)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled, cron }),
      });
      await refreshData();
    }}
    onRunJob={async (jobName) => {
      const res = await apiJson<{
        job_name: string;
        status: string;
        summary: Record<string, unknown>;
      }>(`/api/jobs/${encodeURIComponent(jobName)}/run`, { method: "POST" });
      await refreshData();
      return res;
    }}
    onRestoreIgnoredInstrument={async (instrumentId) => {
      await apiJson(`/api/settings/ignored-instruments/${instrumentId}`, {
        method: "DELETE",
      });
      await refreshData();
    }}
    onRunBackup={async () => {
      await apiJson("/api/jobs/backup/run", { method: "POST" });
      await refreshData();
    }}
    onResetNotes={async () => {
      await apiJson("/api/settings/notes/reset", { method: "POST" });
      await refreshData();
    }}
  />
  <p className="mt-6 text-sm text-ink-muted">
    Your planning questions, their answers and what to do next:{" "}
    <a href="#planning" className={buttonClass("link", "sm")}>Financial planning →</a>
  </p>
  </>
);
