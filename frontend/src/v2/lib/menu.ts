/** The menu: ten entries, some with several pages, which show as a strip of tabs at the top of each. */
export type NavTab =
  | "todo"
  | "overview"
  | "holdings"
  | "health"
  | "tax"
  | "inbox"
  | "files"
  | "reconcile"
  | "bank"
  | "recurring"
  | "insurance"
  | "cards"
  | "loans"
  | "missing"
  | "planning"
  | "overlap"
  | "settings";

export interface NavBadge {
  count: number;
  tone: "warning" | "info";
  label?: string;
}

export interface MenuEntry {
  /** The page the entry opens: its first tab when it has several. */
  id: NavTab;
  label: string;
  shortLabel: string;
  /** Its pages, as the strip names them. */
  tabs?: ReadonlyArray<{ id: NavTab; label: string }>;
}

export const MENU: readonly MenuEntry[] = [
  { id: "todo", label: "To do", shortLabel: "To do" },
  { id: "overview", label: "Summary", shortLabel: "Summary" },
  {
    id: "holdings", label: "Investments", shortLabel: "Invest",
    tabs: [
      { id: "holdings", label: "Holdings" },
      { id: "overlap", label: "Look-through" },
      { id: "health", label: "Quality" },
    ],
  },
  {
    id: "bank", label: "Bank", shortLabel: "Bank",
    tabs: [
      { id: "bank", label: "Payments" },
      { id: "recurring", label: "Recurring" },
      { id: "reconcile", label: "Reconcile" },
    ],
  },
  {
    id: "loans", label: "Loans", shortLabel: "Loans",
    tabs: [
      { id: "loans", label: "Loans" },
      { id: "cards", label: "Credit cards" },
    ],
  },
  { id: "insurance", label: "Insurance", shortLabel: "Insurance" },
  { id: "tax", label: "Tax", shortLabel: "Tax" },
  { id: "planning", label: "Answers", shortLabel: "Answers" },
  {
    id: "files", label: "Files", shortLabel: "Files",
    tabs: [
      { id: "files", label: "Import & export" },
      // Temporary, with v2/pages/MissingPage.tsx.
      { id: "missing", label: "Missing files" },
      { id: "inbox", label: "Inbox" },
    ],
  },
  { id: "settings", label: "Settings", shortLabel: "Settings" },
];

export const NAV_TABS: readonly NavTab[] = MENU.flatMap((entry) => entry.tabs?.map((tab) => tab.id) ?? [entry.id]);

/** The phone's bottom bar; the rest is behind More. */
export const PHONE_FIRST: readonly NavTab[] = ["todo", "overview", "holdings", "bank"];

/** The menu entry a page is under. */
export const entryOf = (tab: NavTab): MenuEntry =>
  MENU.find((entry) => entry.id === tab || entry.tabs?.some((t) => t.id === tab)) ?? MENU[1];

/** Pages whose own name isn't their tab's: the tab says what it is among its neighbours. */
const OWN_NAMES: Partial<Record<NavTab, string>> = { bank: "Bank" };

/** The name of a page, for the browser's tab and the quick search. */
export function pageName(tab: NavTab): string {
  const entry = entryOf(tab);
  return OWN_NAMES[tab] ?? entry.tabs?.find((t) => t.id === tab)?.label ?? entry.label;
}

/** Addresses from before a page was renamed or joined another. */
const OLD_ADDRESSES: Record<string, NavTab> = { attention: "todo" };

/** The page an address names (`#recurring`, `/attention`), or null for none of ours. */
export function pageAt(name: string): NavTab | null {
  const known = OLD_ADDRESSES[name] ?? name;
  return NAV_TABS.includes(known as NavTab) ? (known as NavTab) : null;
}

/** What waits on the pages of one entry, added up. A warning on any of them makes it a warning. */
export function entryBadge(entry: MenuEntry, badges: Partial<Record<NavTab, NavBadge>>): NavBadge | undefined {
  const own = (entry.tabs?.map((tab) => tab.id) ?? [entry.id]).flatMap((id) => badges[id] ?? []).filter((b) => b.count > 0);
  if (own.length === 0) return undefined;
  if (own.length === 1) return own[0];
  return {
    count: own.reduce((sum, badge) => sum + badge.count, 0),
    tone: own.some((badge) => badge.tone === "warning") ? "warning" : "info",
  };
}
