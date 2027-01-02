import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { LoginPage } from "./components/LoginPage";
import { MeetingRoom } from "./components/MeetingRoom";
import { GrowthPage } from "./growth/GrowthPage";
import { SpherePage } from "./mind/SpherePage";
import { NewsPage } from "./news/NewsPage";
import TeamPage from "./people/TeamPage";
import { PnlPage } from "./pnl/PnlPage";
import { RiverPage } from "./river/RiverPage";
import { SettingsPage } from "./settings/SettingsPage";
import { AppShell } from "./shell/AppShell";
import { normalizeView, type View } from "./shell/nav";
import { useTheme } from "./theme";

type Session = "checking" | "in" | "out";

export type { View };

export function App() {
  const [session, setSession] = useState<Session>("checking");
  const [theme, toggleTheme] = useTheme();
  const [view, setView] = useState<View>("room");
  // The meeting the room's hologram asked the sphere to show.
  const [sphereMeeting, setSphereMeeting] = useState<string | null>(null);
  const navigate = useCallback((next: View | "roles") => {
    setSphereMeeting(null);
    setView(normalizeView(next));
  }, []);
  const openSphere = useCallback((meetingId: string) => {
    setSphereMeeting(meetingId);
    setView("sphere");
  }, []);

  useEffect(() => {
    api.me().then(
      () => setSession("in"),
      () => setSession("out"),
    );
  }, []);

  const loggedOut = useCallback(() => setSession("out"), []);

  if (session === "checking") return null;
  return (
    <>
      {session === "out" ? (
        <LoginPage onLoggedIn={() => setSession("in")} />
      ) : (
        <AppShell
          view={view}
          onNavigate={navigate}
          theme={theme}
          onToggleTheme={toggleTheme}
          onLoggedOut={loggedOut}
        >
          {view === "settings" ? (
            <SettingsPage />
          ) : view === "team" ? (
            <TeamPage onNavigate={navigate} />
          ) : view === "pnl" ? (
            <PnlPage />
          ) : view === "growth" ? (
            <GrowthPage />
          ) : view === "news" ? (
            <NewsPage />
          ) : view === "river" ? (
            <RiverPage onLoggedOut={loggedOut} />
          ) : view === "sphere" ? (
            <SpherePage
              initialMeeting={sphereMeeting}
              onLoggedOut={loggedOut}
            />
          ) : (
            <MeetingRoom
              onLoggedOut={loggedOut}
              onNavigate={navigate}
              onOpenSphere={openSphere}
            />
          )}
        </AppShell>
      )}
    </>
  );
}
