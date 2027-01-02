import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { type ReactNode, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useTheme } from "../theme";
import { AppShell } from "./AppShell";
import type { View } from "./nav";

const mocks = vi.hoisted(() => ({
  summary: vi.fn(),
  reflections: vi.fn(),
  meetings: vi.fn(),
  logout: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));

function mockWidth(compact: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: compact,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

function Harness({
  onNavigate,
  children,
}: {
  onNavigate: (v: View) => void;
  children?: ReactNode;
}) {
  const [view, setView] = useState<View>("room");
  const [theme, toggle] = useTheme();
  return (
    <AppShell
      view={view}
      onNavigate={(v) => {
        onNavigate(v);
        setView(v);
      }}
      theme={theme}
      onToggleTheme={toggle}
      onLoggedOut={() => {}}
    >
      {children}
    </AppShell>
  );
}

beforeEach(() => {
  mockWidth(false);
  localStorage.clear();
  delete document.documentElement.dataset.theme;
  mocks.summary.mockResolvedValue({
    llm_cost_usd: "1.5",
    llm_cost_aud: "2.3",
    cash_usd: "0",
    equity_usd: "0",
    effective_equity_usd: "0",
    net_pnl_usd: "-25.50",
    net_pnl_pct: "-0.0026",
    broker: "fake",
  });
  mocks.reflections.mockResolvedValue({ pending: 3 });
  mocks.meetings.mockResolvedValue([{ status: "running" }]);
  mocks.logout.mockResolvedValue(undefined);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("TopBar", () => {
  it("navigates and marks the current page", async () => {
    const onNavigate = vi.fn();
    render(<Harness onNavigate={onNavigate} />);
    const nav = screen.getByRole("navigation");
    expect(
      screen
        .getByRole("button", { name: "Meeting room" })
        .getAttribute("aria-current"),
    ).toBe("page");
    for (const [name, view] of [
      ["Mind sphere", "sphere"],
      ["Opinion river", "river"],
      ["Team", "team"],
      ["P&L", "pnl"],
      [/Growth/, "growth"],
      ["News", "news"],
      ["Settings", "settings"],
      ["Meeting room", "room"],
    ] as const) {
      fireEvent.click(screen.getByRole("button", { name }));
      expect(onNavigate).toHaveBeenLastCalledWith(view);
      expect(
        screen.getByRole("button", { name }).getAttribute("aria-current"),
      ).toBe("page");
    }
    expect(nav.querySelectorAll("[aria-current]").length).toBe(1);
    await waitFor(() => expect(mocks.meetings).toHaveBeenCalled());
  });

  it("shows pending proposals, spend and the live dot", async () => {
    render(<Harness onNavigate={() => {}} />);
    expect((await screen.findByTestId("growth-badge")).textContent).toBe("3");
    expect(await screen.findByTestId("live-dot")).toBeTruthy();
    expect(await screen.findByText(/1\.50/)).toBeTruthy();
  });

  it.each([
    ["fake", "Paper", "Real money"],
    ["moomoo-simulate", "Paper", "Real money"],
    ["moomoo-real", "Real money", "Paper"],
  ])("labels a %s account as %s", async (broker, shown, hidden) => {
    mocks.summary.mockResolvedValue({
      llm_cost_usd: "0",
      llm_cost_aud: "0",
      cash_usd: "0",
      equity_usd: "0",
      effective_equity_usd: "0",
      broker,
    });
    render(<Harness onNavigate={() => {}} />);
    expect(await screen.findByText(shown)).toBeTruthy();
    expect(screen.queryByText(hidden)).toBeNull();
  });

  it("claims no account type while the gateway does not answer", async () => {
    mocks.summary.mockResolvedValue({
      llm_cost_usd: "1.5",
      llm_cost_aud: "0",
      cash_usd: null,
      equity_usd: null,
      effective_equity_usd: null,
      broker: null,
    });
    render(<Harness onNavigate={() => {}} />);
    expect(await screen.findByText(/1\.50/)).toBeTruthy();
    expect(screen.queryByText("Paper")).toBeNull();
    expect(screen.queryByText("Real money")).toBeNull();
  });

  it("shows the total profit or loss and opens its page", async () => {
    const onNavigate = vi.fn();
    render(<Harness onNavigate={onNavigate} />);
    fireEvent.click(await screen.findByText("-$25.50"));
    expect(onNavigate).toHaveBeenLastCalledWith("pnl");
  });

  it("flips the theme and remembers it", async () => {
    render(<Harness onNavigate={() => {}} />);
    expect(document.documentElement.dataset.theme).toBe("dark");
    fireEvent.click(screen.getByRole("button", { name: "Light theme" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(localStorage.getItem("ai-trader.theme")).toBe("light");
    fireEvent.click(screen.getByRole("button", { name: "Dark theme" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    await waitFor(() => expect(mocks.summary).toHaveBeenCalled());
  });

  it("shows a dot on the closed phone menu while proposals wait", async () => {
    mockWidth(true);
    render(<Harness onNavigate={() => {}} />);
    expect(await screen.findByTestId("menu-pending-dot")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Menu" }));
    expect(screen.queryByTestId("menu-pending-dot")).toBeNull();
  });

  it("folds the nav into a menu on a phone", async () => {
    mockWidth(true);
    const onNavigate = vi.fn();
    render(<Harness onNavigate={onNavigate} />);
    expect(screen.queryByRole("navigation")).toBeNull();
    const menu = screen.getByRole("button", { name: "Menu" });
    expect(menu.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(menu);
    expect(menu.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Team" }));
    expect(onNavigate).toHaveBeenCalledWith("team");
    expect(menu.getAttribute("aria-expanded")).toBe("false");
    await waitFor(() => expect(mocks.summary).toHaveBeenCalled());
  });
});

describe("inside the desktop app", () => {
  afterEach(() => {
    cleanup();
    window.history.replaceState(null, "", "/");
    delete window.pywebview;
  });

  it("offers the app's setup page in place of logging out", async () => {
    mocks.summary.mockResolvedValue(null);
    mocks.reflections.mockResolvedValue({ pending: 0 });
    mocks.meetings.mockResolvedValue([]);
    mockWidth(false);
    const openSetup = vi.fn().mockResolvedValue(undefined);
    window.history.replaceState(null, "", "/?app=desktop");
    window.pywebview = { api: { open_setup: openSetup } };
    render(<Harness onNavigate={() => {}} />);
    expect(screen.queryByRole("button", { name: "Log out" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "App setup" }));
    expect(openSetup).toHaveBeenCalledOnce();
  });
});
