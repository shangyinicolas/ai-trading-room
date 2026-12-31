import { type ReactNode, useEffect, useState } from "react";
import { api } from "../api/client";
import type { SummaryOut } from "../api/types.gen";
import type { Theme } from "../theme";
import type { View } from "./nav";
import { TopBar } from "./TopBar";

interface Props {
  view: View;
  onNavigate: (view: View) => void;
  theme: Theme;
  onToggleTheme: () => void;
  onLoggedOut: () => void;
  children: ReactNode;
}

/** The top bar on every page, with the page filling the rest of the height. */
export function AppShell({
  view,
  onNavigate,
  theme,
  onToggleTheme,
  onLoggedOut,
  children,
}: Props) {
  const [summary, setSummary] = useState<SummaryOut | null>(null);
  const [pending, setPending] = useState(0);
  const [live, setLive] = useState(false);

  useEffect(() => {
    let active = true;
    const load = () => {
      // These are niceties: a failure just leaves the old values.
      api.summary().then(
        (s) => active && setSummary(s),
        () => {},
      );
      api.reflections().then(
        (g) => active && setPending(g.pending),
        () => {},
      );
      api.meetings().then(
        (list) => active && setLive(list.some((m) => m.status === "running")),
        () => {},
      );
    };
    load();
    const timer = setInterval(load, 15_000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <div className="flex h-full flex-col bg-bg text-fg">
      <TopBar
        view={view}
        onNavigate={onNavigate}
        theme={theme}
        onToggleTheme={onToggleTheme}
        onLogout={() => void api.logout().finally(onLoggedOut)}
        pending={pending}
        summary={summary}
        live={live}
      />
      <div className="flex min-h-0 flex-1 flex-col">{children}</div>
    </div>
  );
}
