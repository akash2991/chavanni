export type FilesTab = "import" | "bank" | "add" | "export" | "files";

const TABS: readonly string[] = ["import", "bank", "add", "export", "files"] satisfies FilesTab[];

/** The tab an address names. */
export function filesTabIn(name: string | null | undefined): FilesTab {
  return name && TABS.includes(name) ? (name as FilesTab) : "import";
}

/**
 * Where a part of another page has moved to, or null for an address that is still right. Import and
 * the list of imports were tabs of the Inbox, and the files check a view of Reconcile; bookmarks,
 * alerts and links on shared screens still say so.
 */
export function movedTab(page: string, tab: string | null | undefined, view: string | null | undefined): FilesTab | null {
  if (page === "inbox" && tab === "upload") return "import";
  if ((page === "inbox" && tab === "history") || (page === "reconcile" && view === "files")) return "files";
  return null;
}
