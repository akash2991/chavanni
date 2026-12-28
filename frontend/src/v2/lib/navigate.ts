import type { OverviewNavigate as UpstreamNavigate } from "../../lib/overview";
import type { NavTab } from "../adapted/components/shell/AppShell";

/** Upstream's, with our own pages (Bank, Attention, Import & export) as places to go. */
export type OverviewNavigate = (tab: NavTab, extra?: Parameters<UpstreamNavigate>[1]) => void;
