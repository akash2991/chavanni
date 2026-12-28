import React from "react";
import { Button } from "../../../components/ui";
import { AlertTriangle, RefreshCw } from "../../../components/ui/icons";
import { formatIstTimeOrDay } from "../../../lib/istDate";

export interface SyncState {
  syncing: boolean;
  /** The last sync from this page left something out. */
  failed: boolean;
  /** When a feed last ran without an error; null if none did, undefined while that isn't known. */
  checkedAt: string | null | undefined;
  sampleMode: boolean;
  onSync: () => void;
  /** Opens the list of feeds, which says what went wrong with each. */
  onShowFeeds: () => void;
}

function syncText({ syncing, failed, checkedAt, sampleMode }: SyncState): string {
  if (sampleMode) return "Not available with sample data";
  if (syncing) return "Syncing prices and rates…";
  if (failed) return "Some feeds failed";
  if (checkedAt === undefined) return "Saved locally";
  return checkedAt ? `Synced ${formatIstTimeOrDay(checkedAt)}` : "Not synced yet";
}

/** Gets new prices, rates and fund data for every page. */
export const SyncButton: React.FC<{ sync: SyncState; showName: boolean; className?: string }> = ({
  sync,
  showName,
  className,
}) => {
  const Icon = sync.failed && !sync.syncing ? AlertTriangle : RefreshCw;
  return (
    <Button
      size="sm"
      className={className}
      disabled={sync.sampleMode}
      aria-busy={sync.syncing || undefined}
      title={`Sync feeds. ${syncText(sync)}`}
      onClick={() => {
        if (!sync.syncing) sync.onSync();
      }}
      icon={<Icon className={sync.syncing ? "animate-spin motion-reduce:animate-none" : undefined} />}
    >
      <span className={showName ? undefined : "sr-only"}>Sync feeds</span>
    </Button>
  );
};

/** How the last sync went. After a failure it is a link to the feeds. */
export const SyncStatus: React.FC<{ sync: SyncState }> = ({ sync }) =>
  sync.failed && !sync.syncing ? (
    <button type="button" className="text-warning underline underline-offset-2" onClick={sync.onShowFeeds}>
      Some feeds failed: see which
    </button>
  ) : (
    <>{syncText(sync)}</>
  );
