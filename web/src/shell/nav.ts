import {
  type LucideIcon,
  MessagesSquare,
  Newspaper,
  Orbit,
  SlidersHorizontal,
  Sparkles,
  Users,
  Wallet,
  Waves,
} from "lucide-react";
import type { Key } from "../i18n";

export type View =
  | "room"
  | "pnl"
  | "sphere"
  | "river"
  | "team"
  | "growth"
  | "news"
  | "settings";

export interface NavItem {
  view: View;
  label: Key;
  icon: LucideIcon;
}

/** The top bar's pages, in order. */
export const NAV_ITEMS: NavItem[] = [
  { view: "room", label: "navRoom", icon: MessagesSquare },
  { view: "pnl", label: "pnlPage", icon: Wallet },
  { view: "sphere", label: "navSphere", icon: Orbit },
  { view: "river", label: "navRiver", icon: Waves },
  { view: "team", label: "navTeam", icon: Users },
  { view: "growth", label: "growth", icon: Sparkles },
  { view: "news", label: "newsPage", icon: Newspaper },
  { view: "settings", label: "settingsPage", icon: SlidersHorizontal },
];

/** Old links and state used "roles" for what is now the team page. */
export function normalizeView(view: View | "roles"): View {
  return view === "roles" ? "team" : view;
}
