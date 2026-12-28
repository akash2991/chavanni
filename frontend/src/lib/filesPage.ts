export type FilesTab = "import" | "bank" | "add" | "export";

/** The tab an address names. `upload` is what Import was called in the Inbox. */
export function filesTabIn(name: string | null | undefined): FilesTab {
  return name === "bank" || name === "add" || name === "export" ? name : "import";
}
