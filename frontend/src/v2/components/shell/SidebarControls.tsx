import React, { Suspense } from "react";
import { CurrencySwitch } from "../money/CurrencySwitch";
import { Button, IconButton, Menu, Spinner } from "../../../components/ui";
import { Check, Eye, EyeOff, Keyboard, LogOut, Palette, Search, Users } from "../../../components/ui/icons";
import type { CurrencySwitchState } from "../../hooks/useCurrencyChoice";
import { SyncButton, SyncStatus, type SyncState } from "./SyncFeeds";

const LoadedThemeMenu = React.lazy(() =>
  import("../../adapted/components/common/ThemePicker").then((m) => ({ default: m.ThemeMenu }))
);

/** The Theme button. Its list of themes loads after the page; until then the button looks the same. */
const ThemeMenu: React.FC<{ side: "top" | "right"; showName: boolean; className?: string }> = (props) => (
  <Suspense
    fallback={
      <Button variant="ghost" size="sm" icon={<Palette />} aria-label="Theme" aria-busy className={props.className}>
        {props.showName && <span>Theme</span>}
      </Button>
    }
  >
    <LoadedThemeMenu {...props} />
  </Suspense>
);

/**
 * The controls that work on every page, in the sidebar instead of a bar across the top. `narrow`
 * is the 60px sidebar of small windows, where each control is an icon with its name in a tooltip.
 */
export interface GlobalControls {
  privacy: boolean;
  onTogglePrivacy: () => void;
  currency: CurrencySwitchState;
  onLogout: () => void;
  onOpenShortcuts: () => void;
  loading: boolean;
  sync: SyncState;
}

export interface ScopeChoice {
  value: string;
  label: string;
}

/** Whose figures are shown, for the narrow sidebar: the name stays readable under the icon. */
export const NarrowScope: React.FC<{
  choices: ScopeChoice[];
  value: string;
  onChoose: (value: string) => void;
}> = ({ choices, value, onChoose }) => {
  const chosen = choices.find((c) => c.value === value)?.label ?? choices[0].label;
  return (
    <Menu
      align="start"
      trigger={
        <button
          type="button"
          title={`Scope: ${chosen}`}
          aria-label={`PAN scope: ${chosen}`}
          className="motion-colors flex w-full flex-col items-center gap-0.5 rounded-item py-1 text-ink hover:bg-surface-hover"
        >
          <Users aria-hidden className="size-4 shrink-0" />
          <span className="line-clamp-2 w-full px-0.5 text-center text-2xs font-semibold leading-tight wrap-anywhere">
            {chosen.replace(/ [(·].*$/, "")}
          </span>
        </button>
      }
      items={choices.map((c) => ({
        icon: <Check aria-hidden className={c.value === value ? "size-3.5" : "invisible size-3.5"} />,
        label: (
          <>
            {c.label}
            {c.value === value && <span className="sr-only"> (chosen)</span>}
          </>
        ),
        onSelect: () => onChoose(c.value),
      }))}
    />
  );
};

export const SearchButton: React.FC<{ layout: "wide" | "icon"; onClick: () => void }> = ({ layout, onClick }) => (
  <Button
    size="sm"
    variant={layout === "wide" ? "secondary" : "ghost"}
    className={layout === "wide" ? "w-full" : undefined}
    onClick={onClick}
    title="Quick jump & search (Ctrl/⌘K)"
    aria-label="Search ⌘K, open quick jump command palette"
    icon={<Search />}
  >
    {layout === "wide" && (
      <span className="flex flex-1 items-center justify-between gap-1.5">
        <span>Search…</span>
        <kbd className="cv-kbd">⌘K</kbd>
      </span>
    )}
  </Button>
);

export const PrivacyButton: React.FC<{
  privacy: boolean;
  onToggle: () => void;
  showName: boolean;
  className?: string;
}> = ({ privacy, onToggle, showName, className }) => (
  <Button
    size="sm"
    className={className}
    onClick={onToggle}
    title={`${privacy ? "Show" : "Hide"} amounts (shortcut: P)`}
    aria-pressed={privacy}
    icon={privacy ? <EyeOff /> : <Eye />}
  >
    <span className={showName ? undefined : "sr-only"}>{privacy ? "Masked" : "Privacy"}</span>
  </Button>
);

/** The sidebar's foot: how amounts look, the theme, new prices, and signing out. */
export const SidebarFoot: React.FC<GlobalControls & { narrow: boolean }> = ({ narrow, ...c }) => {
  const privacy = (
    <PrivacyButton
      privacy={c.privacy}
      onToggle={c.onTogglePrivacy}
      showName={!narrow}
      className={narrow ? undefined : "min-w-0 flex-1"}
    />
  );
  const theme = <ThemeMenu side="right" showName={!narrow} className={narrow ? undefined : "min-w-0 flex-1"} />;
  const shortcuts = (
    <IconButton label="Keyboard shortcuts" title="Keyboard shortcuts (?)" size="sm" onClick={c.onOpenShortcuts}>
      <Keyboard />
    </IconButton>
  );
  const signOut = (
    <IconButton label="Sign out" size="sm" onClick={c.onLogout}>
      <LogOut />
    </IconButton>
  );
  if (narrow) {
    return (
      <div className="flex shrink-0 flex-col items-center gap-1 border-t border-rule py-2 [@media(max-height:1000px)]:gap-0.5 [@media(max-height:1000px)]:py-1">
        <span role="status" aria-live="polite" className="flex h-3 items-center text-accent">
          {c.loading && (
            <>
              <Spinner className="size-3" />
              <span className="sr-only">Updating…</span>
            </>
          )}
        </span>
        <CurrencySwitch {...c.currency} layout="button" side="right" />
        {privacy}
        {theme}
        <SyncButton sync={c.sync} showName={false} />
        {shortcuts}
        {signOut}
      </div>
    );
  }
  return (
    <div className="shrink-0 space-y-1.5 border-t border-rule p-2.5">
      <CurrencySwitch {...c.currency} layout="row" />
      <div className="flex items-center gap-1.5">
        {privacy}
        {theme}
      </div>
      <div className="flex items-center justify-between gap-1">
        <SyncButton sync={c.sync} showName className="min-w-0 flex-1" />
        <span className="flex shrink-0">
          {shortcuts}
          {signOut}
        </span>
      </div>
      <div role="status" aria-live="polite" className="flex items-center gap-1.5 px-1 text-2xs text-ink-muted">
        {c.loading && !c.sync.syncing ? (
          <>
            <Spinner className="size-2.5 text-accent" /> Updating…
          </>
        ) : (
          <SyncStatus sync={c.sync} />
        )}
      </div>
    </div>
  );
};

/** On a phone, under the screens in the More menu: what its top bar has no room for. */
export const PhoneMoreControls: React.FC<Pick<GlobalControls, "currency" | "onLogout" | "sync">> = ({
  currency,
  onLogout,
  sync,
}) => (
  <div role="group" aria-label="Display and account" className="mt-1.5 space-y-2 border-t border-rule px-1.5 pt-2.5 pb-1">
    <CurrencySwitch {...currency} layout="row" />
    <div className="flex items-center gap-2">
      <SyncButton sync={sync} showName className="flex-1" />
      <span role="status" className="min-w-0 flex-1 text-xs text-ink-muted">
        <SyncStatus sync={sync} />
      </span>
    </div>
    <div className="flex items-center gap-1.5">
      <ThemeMenu showName side="top" className="min-w-0 flex-1" />
      <Button size="sm" variant="ghost" className="min-w-0 flex-1" icon={<LogOut />} onClick={onLogout}>
        Sign out
      </Button>
    </div>
  </div>
);
