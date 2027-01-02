import { LogOut, Menu, Moon, Plug, Sun, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { SummaryOut } from "../api/types.gen";
import { gainTone, signedMoney, signedPercent } from "../components/format";
import { useI18n } from "../i18n";
import type { Theme } from "../theme";
import { NAV_ITEMS, type View } from "./nav";

export interface TopBarProps {
  view: View;
  onNavigate: (view: View) => void;
  theme: Theme;
  onToggleTheme: () => void;
  onLogout: () => void;
  pending: number;
  summary: SummaryOut | null;
  live: boolean;
}

const COMPACT_QUERY = "(max-width: 1023px)";

/** True on phones and small tablets, where the nav folds into a menu. */
function useCompact(): boolean {
  const query = () =>
    typeof window.matchMedia === "function" &&
    window.matchMedia(COMPACT_QUERY).matches;
  const [compact, setCompact] = useState(query);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const list = window.matchMedia(COMPACT_QUERY);
    const update = () => setCompact(list.matches);
    update();
    list.addEventListener?.("change", update);
    return () => list.removeEventListener?.("change", update);
  }, []);
  return compact;
}

declare global {
  interface Window {
    /** Calls into the desktop app (desktop/app.py); absent in a browser. */
    pywebview?: { api: { open_setup: () => Promise<void> } };
  }
}

const inDesktopApp = () =>
  new URLSearchParams(window.location.search).get("app") === "desktop";

const barButton =
  "flex h-11 min-w-11 shrink-0 items-center justify-center gap-1.5 rounded-full px-3 text-sm text-muted transition-colors hover:bg-surface-2 hover:text-fg";

export function TopBar({
  view,
  onNavigate,
  theme,
  onToggleTheme,
  onLogout,
  pending,
  summary,
  live,
}: TopBarProps) {
  const { t } = useI18n();
  const compact = useCompact();
  const [open, setOpen] = useState(false);

  const items = NAV_ITEMS.map((item) => {
    const Icon = item.icon;
    const current = item.view === view;
    return (
      <button
        key={item.view}
        type="button"
        aria-current={current ? "page" : undefined}
        aria-label={
          item.view === "growth" && pending > 0
            ? `${t(item.label)} (${pending})`
            : t(item.label)
        }
        title={t(item.label)}
        onClick={() => {
          setOpen(false);
          onNavigate(item.view);
        }}
        className={`relative flex h-11 min-w-11 items-center gap-2 rounded-full px-3 text-sm whitespace-nowrap transition-colors ${
          current
            ? "bg-accent/15 font-semibold text-accent"
            : "text-muted hover:bg-surface-2 hover:text-fg"
        } ${compact ? "w-full justify-start" : "justify-center"}`}
      >
        <Icon size={16} />
        {/* The pages do not fit as words until the bar is wide; the current
            one always says its name. */}
        <span
          className={compact || current ? "" : "hidden min-[1440px]:inline"}
        >
          {t(item.label)}
        </span>
        {item.view === "growth" && pending > 0 && (
          <span
            data-testid="growth-badge"
            className="flex h-4 min-w-4 items-center justify-center rounded-full bg-down px-1 text-[10px] font-semibold text-white"
          >
            {pending}
          </span>
        )}
      </button>
    );
  });

  return (
    <header className="relative z-20 flex h-16 shrink-0 items-center gap-2 border-b border-line-soft bg-surface/80 px-3 backdrop-blur sm:gap-3 sm:px-5">
      <span className="shrink-0 font-mono text-sm font-semibold tracking-[0.22em] text-fg uppercase">
        {t("appBrand")}
      </span>
      {compact ? (
        <>
          <span className="flex-1" />
          <button
            type="button"
            aria-label={t("menu")}
            title={t("menu")}
            aria-expanded={open}
            aria-controls="shell-menu"
            onClick={() => setOpen((v) => !v)}
            className={`${barButton} relative`}
          >
            {open ? <X size={18} /> : <Menu size={18} />}
            {pending > 0 && !open && (
              <span
                data-testid="menu-pending-dot"
                className="absolute top-2 right-2 h-2.5 w-2.5 rounded-full bg-down"
              />
            )}
          </button>
        </>
      ) : (
        <nav
          aria-label={t("navLabel")}
          className="ml-2 flex min-w-0 items-center gap-1 rounded-full border border-line-soft bg-surface-2/60 p-1"
        >
          {items}
        </nav>
      )}
      {!compact && <span className="flex-1" />}
      <div className="flex shrink-0 items-center gap-1 sm:gap-2">
        {summary?.broker === "moomoo-real" ? (
          // Unlike the paper badge, this one also shows on a phone.
          <span className="rounded-full border border-down bg-down/15 px-2.5 py-1 font-mono text-[11px] font-semibold tracking-widest text-down uppercase">
            {t("realMoneyBadge")}
          </span>
        ) : (
          summary?.broker && (
            <span className="hidden rounded-full border border-warn/40 px-2.5 py-1 font-mono text-[11px] font-semibold tracking-widest text-warn uppercase sm:inline">
              {t("paperBadge")}
            </span>
          )
        )}
        {summary?.net_pnl_usd && (
          <button
            type="button"
            onClick={() => onNavigate("pnl")}
            title={t("pnlTotal")}
            className="num hidden rounded-full px-2 py-1 text-xs transition-colors hover:bg-surface-2 md:inline"
          >
            <span className="mr-1 text-subtle">{t("pnlPage")}</span>
            <span className={`font-semibold ${gainTone(summary.net_pnl_usd)}`}>
              {signedMoney(summary.net_pnl_usd)}
            </span>
            {summary.net_pnl_pct && (
              <span className="ml-1 hidden text-muted lg:inline">
                {signedPercent(summary.net_pnl_pct)}
              </span>
            )}
          </button>
        )}
        {summary && (
          <button
            type="button"
            onClick={() => onNavigate("growth")}
            title={t("costByModel")}
            className="num hidden rounded-full px-2 py-1 text-xs text-muted transition-colors hover:bg-surface-2 hover:text-fg min-[1700px]:inline"
          >
            <span className="mr-1 text-subtle">{t("spendToday")}</span>$
            {Number(summary.llm_cost_usd).toFixed(2)}
          </button>
        )}
        {live && (
          <span
            data-testid="live-dot"
            role="img"
            aria-label={t("live")}
            title={t("live")}
            className="h-2.5 w-2.5 animate-pulse rounded-full bg-up"
          />
        )}
        <button
          type="button"
          aria-label={theme === "dark" ? t("themeLight") : t("themeDark")}
          title={theme === "dark" ? t("themeLight") : t("themeDark")}
          onClick={onToggleTheme}
          className={barButton}
        >
          {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}
        </button>
        {inDesktopApp() ? (
          // The app logs in by itself, so it offers its setup page instead.
          <button
            type="button"
            aria-label={t("appSetup")}
            title={t("appSetup")}
            onClick={() => window.pywebview?.api.open_setup()}
            className={barButton}
          >
            <Plug size={16} />
          </button>
        ) : (
          <button
            type="button"
            aria-label={t("logOut")}
            title={t("logOut")}
            onClick={onLogout}
            className={barButton}
          >
            <LogOut size={16} />
          </button>
        )}
      </div>
      {compact && open && (
        <nav
          id="shell-menu"
          aria-label={t("navLabel")}
          className="absolute inset-x-0 top-full flex flex-col gap-1 border-b border-line-soft bg-surface p-3 shadow-card"
        >
          {items}
        </nav>
      )}
    </header>
  );
}
