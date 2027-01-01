import {
  Activity,
  ArrowLeftRight,
  CircleAlert,
  FileSpreadsheet,
  Inbox,
  Layers,
  LayoutDashboard,
  MoreHorizontal,
  PieChart,
  RefreshCw,
  Settings,
  Upload,
} from "../../../../components/ui/icons";
import { Compass, CreditCard, HandCoins, Landmark, ListTodo, Repeat, ShieldCheck } from "../../../components/icons";
import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ASSET_BUCKETS, METAL_BUCKETS, topBucket, type AssetBucket } from "../../../lib/buckets";
import { panOptionLabel } from "../../../../lib/pan";
import { BrandMark } from "../../../../components/common/BrandMark";
import type { CurrencySwitchState } from "../../../hooks/useCurrencyChoice";
import { useMediaQuery } from "../../../../hooks/useMediaQuery";
import {
  NarrowScope,
  PhoneMoreControls,
  PrivacyButton,
  SearchButton,
  SidebarFoot,
} from "../../../components/shell/SidebarControls";
import type { SyncState } from "../../../components/shell/SyncFeeds";
import { Badge, Button, SegmentedControl, Select, Spinner } from "../../../../components/ui";

export type NavTab =
  | "overview"
  | "attention"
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

export interface PanOption {
  pan: string;
  /** Opaque id: the value used for the scope and in URLs, never the PAN. */
  pan_id: string;
  label: string;
}

export interface NavBadge {
  count: number;
  tone: "warning" | "info";
  label?: string;
}

export interface AppShellProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  /** On views that only filter by person: owners listed after the PANs. No asset filter there. */
  extraOwners?: { value: string; label: string }[];
  pans: PanOption[];
  selectedPan: string;
  onSelectPan: (pan: string) => void;
  selectedBucket: string;
  onSelectBucket: (bucket: string) => void;
  privacy: boolean;
  onTogglePrivacy: () => void;
  currency: CurrencySwitchState;
  sync: SyncState;
  onLogout: () => void;
  dataMode?: "real" | "sample";
  sampleMode?: boolean;
  onLeaveSample?: () => void | Promise<void>;
  /** Set when the server has newer page files than this tab. */
  onReloadForUpdate?: () => void;
  onOpenCommandPalette: () => void;
  onOpenShortcuts: () => void;
  onPrefetchBucket?: (bucket: string) => void;
  onCancelPrefetchBucket?: (bucket: string) => void;
  onPrefetchPanChoices?: () => void;
  onCancelPrefetchPanChoices?: () => void;
  badges?: Partial<Record<NavTab, NavBadge>>;
  loading?: boolean;
  rightPanel?: React.ReactNode;
  children: React.ReactNode;
}

const NAV_GROUPS: Array<{
  title: string;
  items: Array<{
    id: NavTab;
    label: string;
    shortLabel: string;
    icon: React.ComponentType<{ className?: string }>;
  }>;
}> = [
  {
    title: "Portfolio",
    items: [
      { id: "overview", label: "Summary", shortLabel: "Summary", icon: LayoutDashboard },
      { id: "holdings", label: "Holdings", shortLabel: "Holdings", icon: Layers },
    ],
  },
  {
    title: "Review",
    items: [
      { id: "overlap", label: "Look-through", shortLabel: "Look", icon: PieChart },
      { id: "health", label: "Quality", shortLabel: "Quality", icon: Activity },
      { id: "attention", label: "Attention", shortLabel: "Attention", icon: CircleAlert },
      { id: "inbox", label: "Inbox", shortLabel: "Inbox", icon: Inbox },
    ],
  },
  {
    title: "Bank & Tax",
    items: [
      { id: "bank", label: "Bank", shortLabel: "Bank", icon: Landmark },
      { id: "reconcile", label: "Reconcile", shortLabel: "Reconcile", icon: ArrowLeftRight },
      { id: "tax", label: "Tax", shortLabel: "Tax", icon: FileSpreadsheet },
    ],
  },
  {
    title: "Commitments",
    items: [
      { id: "recurring", label: "Recurring", shortLabel: "Recurring", icon: Repeat },
      { id: "insurance", label: "Insurance", shortLabel: "Insurance", icon: ShieldCheck },
      { id: "cards", label: "Credit cards", shortLabel: "Cards", icon: CreditCard },
      { id: "loans", label: "Loans", shortLabel: "Loans", icon: HandCoins },
    ],
  },
  {
    title: "Files & Settings",
    items: [
      // Temporary, with v2/pages/MissingPage.tsx.
      { id: "missing", label: "Missing files", shortLabel: "Missing", icon: ListTodo },
      { id: "planning", label: "Financial planning", shortLabel: "Planning", icon: Compass },
      { id: "files", label: "Import & export", shortLabel: "Files", icon: Upload },
      { id: "settings", label: "Settings", shortLabel: "Settings", icon: Settings },
    ],
  },
];

const FLAT_NAV = NAV_GROUPS.flatMap((g) => g.items);

/** The name of a page, as the menu shows it. */
export function pageName(tab: NavTab): string {
  return FLAT_NAV.find((n) => n.id === tab)?.label ?? "Chavanni";
}

const SCOPE_TABS = new Set<NavTab>(["overview", "attention", "holdings", "health", "tax", "reconcile", "overlap"]);

export const AppShell: React.FC<AppShellProps> = ({
  activeTab,
  onSelectTab,
  extraOwners,
  pans,
  selectedPan,
  onSelectPan,
  selectedBucket,
  onSelectBucket,
  privacy,
  onTogglePrivacy,
  currency,
  sync,
  onLogout,
  dataMode = "real",
  sampleMode = dataMode === "sample",
  onLeaveSample,
  onReloadForUpdate,
  onOpenCommandPalette,
  onOpenShortcuts,
  onPrefetchBucket,
  onCancelPrefetchBucket,
  onPrefetchPanChoices,
  onCancelPrefetchPanChoices,
  badges = {},
  loading = false,
  rightPanel,
  children,
}) => {
  const [moreOpen, setMoreOpen] = useState(false);
  const moreButtonRef = useRef<HTMLButtonElement | null>(null);
  const moreMenuRef = useRef<HTMLDivElement | null>(null);
  const intentTimerRef = useRef<number | null>(null);
  const intentRef = useRef<string | null>(null);
  const intentRunRef = useRef<(() => void) | null>(null);

  const clearIntent = (id?: string) => {
    if (id && intentRef.current !== id) return;
    if (intentTimerRef.current !== null) {
      window.clearTimeout(intentTimerRef.current);
      intentTimerRef.current = null;
    }
    intentRef.current = null;
    intentRunRef.current = null;
  };

  const scheduleIntent = (id: string, run: () => void, delayMs = 100) => {
    clearIntent();
    intentRef.current = id;
    intentRunRef.current = run;
    intentTimerRef.current = window.setTimeout(() => {
      intentTimerRef.current = null;
      if (intentRef.current !== id) return;
      intentRef.current = null;
      const runNow = intentRunRef.current;
      intentRunRef.current = null;
      if (document.visibilityState === "hidden" || window.innerWidth < 640) return;
      runNow?.();
    }, delayMs);
  };

  useEffect(() => {
    return () => {
      if (intentTimerRef.current !== null) {
        window.clearTimeout(intentTimerRef.current);
        intentTimerRef.current = null;
      }
      intentRef.current = null;
      intentRunRef.current = null;
    };
  }, [
    activeTab,
    selectedPan,
    selectedBucket,
    dataMode,
    onPrefetchBucket,
    onPrefetchPanChoices,
  ]);

  // The asset filter is drawn by the chosen theme, so hover and focus are read on its group and
  // matched to a bucket through the data-bucket mark inside each segment.
  const activeBucketRef = useRef<string | null>(null);
  const leaveBucket = () => {
    const id = activeBucketRef.current;
    if (!id) return;
    activeBucketRef.current = null;
    clearIntent(`bucket:${id}`);
    onCancelPrefetchBucket?.(id);
  };
  const enterBucket = (target: EventTarget) => {
    const id = (target as HTMLElement)
      .closest("button, label, [role=radio]")
      ?.querySelector<HTMLElement>("[data-bucket]")?.dataset.bucket;
    if (id && id === activeBucketRef.current) return;
    leaveBucket();
    if (!id) return;
    activeBucketRef.current = id;
    scheduleIntent(`bucket:${id}`, () => onPrefetchBucket?.(id));
  };
  const bucketIntentProps = {
    onPointerOver: (e: React.PointerEvent<HTMLElement>) => {
      if (e.pointerType === "mouse") enterBucket(e.target);
    },
    onPointerLeave: leaveBucket,
    onFocus: (e: React.FocusEvent<HTMLElement>) => enterBucket(e.target),
    onBlur: leaveBucket,
  };
  const chooseBucket = (id: string) => {
    clearIntent(`bucket:${id}`);
    onSelectBucket(id);
  };
  const selectedTop = topBucket(selectedBucket);
  const chooseTopBucket = (id: string) => {
    // Pressing Metals again keeps Gold or Silver on, as pressing any other chosen filter does.
    if (id !== selectedTop) chooseBucket(id);
  };
  const segments = (buckets: readonly AssetBucket[], selected: string) => buckets.map((b) => ({
    value: b.id,
    label: (
      <span data-bucket={b.id} className="inline-flex items-center gap-1">
        {b.short && (
          <span aria-hidden className="sm:hidden">
            {b.short}
          </span>
        )}
        <span className={b.short && "max-sm:sr-only"}>{b.label}</span>
        {loading && selected === b.id && <Spinner className="size-2.5" />}
      </span>
    ),
  }));
  const bucketItems = segments(ASSET_BUCKETS, selectedTop);

  useEffect(() => {
    if (!moreOpen) return;
    const first = moreMenuRef.current?.querySelector<HTMLButtonElement>("button");
    first?.focus();
    // The theme picker opens from this menu, outside its box.
    const inPopup = (el: Element | null) => !!el?.closest('[role="dialog"]');
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !inPopup(document.activeElement)) {
        e.preventDefault();
        setMoreOpen(false);
        moreButtonRef.current?.focus();
      }
    };
    const onPress = (e: PointerEvent) => {
      const target = e.target as Element;
      if (inPopup(target)) return;
      if (!moreMenuRef.current?.contains(target) && !moreButtonRef.current?.contains(target)) {
        setMoreOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onPress, true);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onPress, true);
    };
  }, [moreOpen]);

  // The phone's top bar and the strips below it come and go, and wrap, so the height is measured.
  // With a sidebar and no strip, there is no bar at all.
  const headerRef = useRef<HTMLElement>(null);
  const [headerHeight, setHeaderHeight] = useState(0);
  useLayoutEffect(() => {
    const header = headerRef.current;
    if (!header) return;
    const measure = () => setHeaderHeight(header.offsetHeight);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(header);
    return () => observer.disconnect();
  }, []);

  const showScopeBar = SCOPE_TABS.has(activeTab) || extraOwners !== undefined;

  const sidebar = useMediaQuery("(min-width: 768px)");
  const wideSidebar = useMediaQuery("(min-width: 1280px)");
  const scopeChoices = [
    { value: "", label: "Family (All PANs)" },
    ...pans.map((p) => ({ value: p.pan_id, label: panOptionLabel(p) })),
    ...(extraOwners ?? []),
  ];
  const choosePan = (next: string) => {
    clearIntent("pan");
    onSelectPan(next);
  };

  const scopePicker = (
    <span
      className={sidebar ? "flex min-w-0 w-full" : "inline-flex min-w-0"}
      title={scopeChoices.find((c) => c.value === selectedPan)?.label}
      onPointerEnter={(e) => {
        if (e.pointerType === "mouse") {
          scheduleIntent("pan", () => onPrefetchPanChoices?.());
        }
      }}
      onPointerLeave={() => {
        clearIntent("pan");
        onCancelPrefetchPanChoices?.();
      }}
      onFocus={() => scheduleIntent("pan", () => onPrefetchPanChoices?.(), 250)}
      onBlur={() => {
        clearIntent("pan");
        onCancelPrefetchPanChoices?.();
      }}
    >
      {sidebar && !wideSidebar ? (
        <NarrowScope choices={scopeChoices} value={selectedPan} onChoose={choosePan} />
      ) : (
        <Select
          label="PAN scope"
          appearance="plain"
          value={selectedPan}
          onValueChange={choosePan}
          options={scopeChoices}
          className={sidebar ? "w-full justify-between" : "max-w-full"}
        />
      )}
    </span>
  );

  const mobilePrimaryTabs: NavTab[] = ["overview", "holdings", "health", "tax", "inbox"];
  const mobileMoreTabs: NavTab[] = ["overlap", "attention", "bank", "reconcile", "recurring", "insurance", "cards", "loans", "missing", "planning", "files", "settings"];

  return (
    <div
      className="min-h-screen flex bg-surface text-ink"
      style={{ "--cv-top-bar": `${headerHeight}px` } as React.CSSProperties}
    >
      {/* Desktop & Tablet Left Rail: contents spine at xl, 60px at md */}
      <aside aria-label="Left navigation rail" className="cv-rail hidden md:flex md:flex-col md:w-[60px] xl:w-[188px] shrink-0 border-r border-rule bg-rail sticky top-0 z-(--z-panel) h-screen overflow-y-auto">
        <div className="h-header shrink-0 px-3.5 flex items-center gap-2.5 border-b border-rule">
          <BrandMark size={30} />
          <div className="hidden xl:block min-w-0">
            <div className="cv-wordmark font-serif-display text-xl font-semibold leading-none tracking-tight text-ink">
              Chavanni
            </div>
            <div className="cv-tagline text-2xs label-case tracking-caps font-semibold text-ink-muted mt-1.5 font-label">
              Wealth passbook
            </div>
          </div>
        </div>

        <div className={`shrink-0 space-y-2 border-b border-rule ${wideSidebar ? "p-2.5" : "flex flex-col items-center p-1.5 [@media(max-height:850px)]:space-y-1 [@media(max-height:850px)]:py-1"}`}>
          {/* The same height on pages about the whole family, so the menu below doesn't jump. */}
          <div className={`flex w-full flex-col justify-center gap-0.5 ${wideSidebar ? "min-h-12" : "min-h-14"}`}>
            {wideSidebar && (
              <span className="cv-scope-label font-label text-2xs label-case tracking-label font-semibold text-ink-muted">
                Scope
              </span>
            )}
            {showScopeBar ? (
              sidebar && scopePicker
            ) : (
              <span className={wideSidebar ? "flex h-8 items-center text-base text-ink-muted" : "text-center text-2xs text-ink-muted"}>
                Household-wide
              </span>
            )}
          </div>
          <SearchButton layout={wideSidebar ? "wide" : "icon"} onClick={onOpenCommandPalette} />
        </div>

        {/* The rows shrink with the window, so that every screen shows from a height of 800 px. */}
        <nav
          className="min-h-24 flex-1 py-3 [@media(max-height:1000px)]:py-0.5 [@media(max-height:850px)]:py-0 px-2 space-y-0.5 overflow-y-auto"
          style={{ "--nav-rows": FLAT_NAV.length } as React.CSSProperties}
          aria-label="Primary"
        >
          {NAV_GROUPS.map((group) => (
            <div
              key={group.title}
              role="group"
              aria-label={group.title}
              className="space-y-0.5 [@media(max-height:1000px)]:space-y-0 not-first:mt-2 not-first:border-t not-first:border-rule not-first:pt-2 [@media(max-height:1000px)]:not-first:mt-0.5 [@media(max-height:1000px)]:not-first:pt-0.5 [@media(max-height:850px)]:not-first:mt-0 [@media(max-height:850px)]:not-first:pt-0"
            >
              <div
                aria-hidden="true"
                className="hidden px-2 pb-0.5 font-label text-2xs [@media(max-height:1000px)]:leading-none label-case tracking-label font-semibold text-ink-muted xl:block [@media(max-height:850px)]:hidden!"
              >
                {group.title}
              </div>
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = activeTab === item.id;
                const badge = badges[item.id];
                return (
                  <button
                    key={item.id}
                    type="button"
                    title={
                      badge && badge.count > 0
                        ? `${item.label} — ${badge.label ?? `${badge.count} ${badge.count === 1 ? "item needs" : "items need"} attention`}`
                        : item.label
                    }
                    onClick={() => onSelectTab(item.id)}
                    aria-current={active ? "page" : undefined}
                    className={`cv-nav-item relative w-full flex items-center justify-between gap-2 px-2 py-1.5 [@media(max-height:1000px)]:py-[3px] min-h-6 max-h-[max(24px,calc((100dvh-540px)/var(--nav-rows)))] [@media(max-height:1000px)]:max-h-[max(24px,calc((100dvh-440px)/var(--nav-rows)))] [@media(max-height:1000px)]:xl:max-h-[max(24px,calc((100dvh-415px)/var(--nav-rows)))] text-base motion-colors ${
                      active
                        ? "text-ink font-semibold"
                        : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    {active && (
                      <span
                        aria-hidden="true"
                        className="cv-nav-mark forced-colors:hidden absolute left-0 top-1.5 bottom-1.5 w-[2px] bg-indicator"
                      />
                    )}
                    <span className="flex items-center gap-2.5 min-w-0">
                      <span className="cv-nav-index hidden xl:inline font-mono-figure text-2xs text-ink-muted w-4 shrink-0" aria-hidden="true">
                        {String(FLAT_NAV.indexOf(item) + 1).padStart(2, "0")}
                      </span>
                      <Icon className="cv-nav-icon w-4 h-4 shrink-0 xl:hidden" aria-hidden="true" />
                      <span className="cv-nav-label hidden xl:inline truncate font-serif-display text-md">
                        {item.label}
                      </span>
                      <span className="sr-only xl:hidden">{item.label}</span>
                    </span>
                    {badge && badge.count > 0 && (
                      <>
                        <span
                          className={`hidden xl:inline font-mono-figure text-2xs shrink-0 ${
                            badge.tone === "warning"
                              ? "text-warning"
                              : "text-accent"
                          }`}
                        >
                          {badge.count > 99 ? "99+" : badge.count}
                        </span>
                        <span
                          className={`absolute top-0.5 right-0.5 xl:hidden inline-flex items-center justify-center min-w-[15px] h-[15px] px-1 rounded-badge text-2xs font-semibold ${
                            badge.tone === "warning"
                              ? "bg-warning-soft text-warning"
                              : "bg-accent-soft text-accent"
                          }`}
                        >
                          {badge.count > 99 ? "99+" : badge.count}
                        </span>
                        <span className="sr-only">
                          {" "}{badge.label ?? `${badge.count === 1 ? "item needs" : "items need"} attention`}
                        </span>
                      </>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        {sidebar && (
          <SidebarFoot
            narrow={!wideSidebar}
            privacy={privacy}
            onTogglePrivacy={onTogglePrivacy}
            currency={currency}
            onLogout={onLogout}
            onOpenShortcuts={onOpenShortcuts}
            loading={loading}
            sync={sync}
          />
        )}
      </aside>

      {/* Main Column + Optional Push Right Panel */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* The phone's top bar, and the strips for sample data and updates. With a sidebar, only the strips. */}
        <header ref={headerRef} className="cv-topbar sticky top-0 z-(--z-chrome) bg-surface border-b border-rule-strong md:border-b-0!">
        {!sidebar && <div className="h-header px-3 sm:px-6 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="shrink-0">
              <BrandMark size={24} />
            </div>

            {showScopeBar ? (
              scopePicker
            ) : (
              <div className="flex items-center gap-2 text-base font-semibold text-ink">
                <span>
                  {pageName(activeTab)}
                </span>
                <span className="hidden sm:inline text-sm font-normal text-ink-muted">
                  · Household-wide
                </span>
              </div>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {loading && (
              <Badge role="status" aria-live="polite" tone="accent">
                <RefreshCw className="animate-spin" />
                <span className="hidden sm:inline">Updating…</span>
              </Badge>
            )}

            <SearchButton layout="icon" onClick={onOpenCommandPalette} />
            <PrivacyButton privacy={privacy} onToggle={onTogglePrivacy} showName={false} />
          </div>

        </div>}
        {loading && (
          <div
            aria-hidden="true"
            className={`absolute inset-x-0 h-[2px] bg-indicator animate-pulse ${sidebar ? "top-0" : "top-[calc(var(--spacing-header)-2px)]"}`}
          />
        )}
        {sampleMode && (
          <div
            role="status"
            aria-label="Sample data"
            className="px-3 sm:px-6 py-1.5 border-t md:border-t-0 md:border-b border-highlight/50 bg-highlight-soft text-sm text-ink flex items-center justify-between gap-2"
          >
            <div className="flex min-w-0 flex-1 items-center gap-2.5">
              <span className="inline-flex shrink-0 items-center font-label text-2xs font-semibold label-case tracking-label text-highlight">
                Sample data
              </span>
              <span className="hidden sm:inline text-sm text-ink-muted">
                Made-up numbers. Your ledger is unchanged; feeds do not run.
              </span>
              <span className="sm:hidden truncate text-sm text-ink-muted">
                Made-up numbers · your ledger is unchanged
              </span>
            </div>
            <Button
              size="sm"
              title="Leave sample data and delete the sample database"
              onClick={() => void onLeaveSample?.()}
            >
              Leave
            </Button>
          </div>
        )}
        {onReloadForUpdate && (
          <div
            role="status"
            aria-label="Update"
            className="px-3 sm:px-6 py-1.5 border-t md:border-t-0 md:border-b border-rule bg-surface-raised text-sm text-ink flex items-center justify-between gap-2"
          >
            <span className="min-w-0">Chavanni was updated. Reload to use the new version.</span>
            <Button size="sm" onClick={onReloadForUpdate}>
              Reload
            </Button>
          </div>
        )}
        </header>

        {showScopeBar && !extraOwners && (
          <section
            aria-label="Asset type filter"
            aria-busy={loading ? true : undefined}
            className="px-3 sm:px-6 py-1.5 border-b border-rule bg-surface overflow-x-auto"
            {...bucketIntentProps}
          >
            <SegmentedControl
              label="Asset type filter"
              size="sm"
              value={selectedTop}
              onValueChange={chooseTopBucket}
              items={bucketItems}
            />
          </section>
        )}
        {showScopeBar && !extraOwners && selectedTop === "metals" && (
          <section
            aria-label="Metal filter"
            className="px-3 sm:px-6 py-1.5 border-b border-rule bg-surface flex flex-wrap items-center gap-x-3 gap-y-1"
            {...bucketIntentProps}
          >
            <SegmentedControl
              label="Metal"
              size="sm"
              value={selectedBucket}
              onValueChange={chooseBucket}
              items={segments(METAL_BUCKETS, selectedBucket)}
            />
            {selectedBucket !== "metals" && (
              <span className="text-xs text-ink-muted">Funds holding both are under All.</span>
            )}
          </section>
        )}

        <div className="flex-1 flex min-w-0">
          <main className="flex-1 min-w-0 p-4 sm:p-6 pb-24 md:pb-8 max-w-[1600px]">
            {children}
          </main>
          {rightPanel}
        </div>
      </div>

      {/* Mobile Bottom Tab Bar (<768px) */}
      <nav
        aria-label="Mobile navigation"
        className="md:hidden fixed bottom-0 inset-x-0 z-(--z-chrome) bg-surface-raised border-t border-rule-strong flex items-center justify-around h-14 px-0.5"
      >
        {mobilePrimaryTabs.map((tabId) => {
          const item = FLAT_NAV.find((n) => n.id === tabId)!;
          const Icon = item.icon;
          const active = activeTab === item.id;
          const badge = badges[item.id];
          return (
            <button
              key={item.id}
              type="button"
              title={
                badge && badge.count > 0
                  ? `${item.label} — ${badge.label ?? `${badge.count} ${badge.count === 1 ? "item needs" : "items need"} attention`}`
                  : item.label
              }
              onClick={() => {
                onSelectTab(item.id);
                setMoreOpen(false);
              }}
              aria-current={active ? "page" : undefined}
              className={`relative flex-1 min-w-0 flex flex-col items-center justify-center gap-0.5 px-1 py-1 text-xs ${
                active ? "text-accent font-semibold" : "text-ink-muted"
              }`}
            >
              <span className="inline-flex items-center justify-center" aria-hidden="true">
                <Icon className="w-4 h-4 shrink-0" />
              </span>
              <span className="truncate max-w-full">{item.shortLabel}</span>
              {badge && badge.count > 0 && (
                <>
                  <span
                    className={`absolute top-0.5 right-1 inline-flex items-center justify-center min-w-[15px] h-[15px] px-1 rounded-full text-2xs leading-none font-semibold ${
                      badge.tone === "warning"
                        ? "bg-warning text-warning-ink"
                        : "bg-accent text-accent-ink"
                    }`}
                  >
                    {badge.count > 99 ? "99+" : badge.count}
                  </span>
                  <span className="sr-only">
                    {" "}{badge.label ?? `${badge.count === 1 ? "item needs" : "items need"} attention`}
                  </span>
                </>
              )}
            </button>
          );
        })}
        <div className="relative">
          <button
            ref={moreButtonRef}
            type="button"
            aria-haspopup="menu"
            aria-expanded={moreOpen}
            aria-current={mobileMoreTabs.includes(activeTab) ? "true" : undefined}
            onClick={() => setMoreOpen((v) => !v)}
            className={`flex flex-col items-center justify-center gap-0.5 px-2 py-1 text-xs ${
              mobileMoreTabs.includes(activeTab)
                ? "text-accent font-semibold"
                : "text-ink-muted"
            }`}
          >
            <MoreHorizontal className="w-4 h-4" />
            <span>More</span>
            {(badges.attention?.count ?? 0) > 0 && (
                <span aria-hidden className="absolute top-0.5 right-0 inline-flex items-center justify-center min-w-[15px] h-[15px] px-1 rounded-full text-2xs leading-none font-semibold bg-warning text-warning-ink">
                  {badges.attention!.count}
                </span>
            )}
          </button>
          {moreOpen && (
            <div
              ref={moreMenuRef}
              className="absolute bottom-14 right-0 w-64 max-h-[calc(100dvh-8rem)] overflow-y-auto rounded-popup border border-rule-strong bg-surface-raised shadow-raised p-1.5"
            >
              <div role="menu" aria-label="More screens">
              {mobileMoreTabs.map((tabId) => {
                const item = FLAT_NAV.find((n) => n.id === tabId)!;
                const Icon = item.icon;
                const active = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="menuitem"
                    aria-current={active ? "page" : undefined}
                    onClick={() => {
                      onSelectTab(item.id);
                      setMoreOpen(false);
                    }}
                    className={`w-full flex items-center gap-2 px-3 py-2 text-base rounded-item ${
                      active
                        ? "bg-accent-soft text-accent font-semibold"
                        : "hover:bg-surface-hover"
                    }`}
                  >
                    <Icon className="w-4 h-4" />
                    <span>{item.label}</span>
                    {tabId === "attention" && (badges.attention?.count ?? 0) > 0 && (
                      <span className="ml-auto font-mono-figure text-sm text-warning">
                        {badges.attention!.count}
                        <span className="sr-only"> to act on</span>
                      </span>
                    )}
                  </button>
                );
              })}
              </div>
              <PhoneMoreControls currency={currency} onLogout={onLogout} sync={sync} />
            </div>
          )}
        </div>
      </nav>
    </div>
  );
};
