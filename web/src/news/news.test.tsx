import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AlertListOut,
  BriefingOut,
  NewsListOut,
  SourcesOut,
  StoredItem,
} from "../api/types.gen";
import { NewsPage } from "./NewsPage";

const mocks = vi.hoisted(() => ({
  news: vi.fn(),
  newsAlerts: vi.fn(),
  newsSources: vi.fn(),
  newsBriefing: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));

function stored(over: Partial<StoredItem["item"]>, score?: number): StoredItem {
  return {
    filter_reason: "held",
    passed_filter: true,
    item: {
      category: "stock",
      fetched_at: "2026-12-04T15:00:05Z",
      headline: "Acme recalls its flagship",
      item_id: "alpaca:1",
      official: false,
      published_at: "2026-12-04T15:00:00Z",
      source: "alpaca",
      summary: "",
      symbols: ["ACME"],
      url: null,
      ...over,
    },
    verdict:
      score === undefined
        ? null
        : {
            score,
            scope: "symbol",
            direction: "bearish",
            urgency: "now",
            reason: "A recall hits the main product.",
            affected_symbols: ["ACME"],
            origin: "llm",
            triaged_at: "2026-12-04T15:00:09Z",
          },
  };
}

const ITEMS: NewsListOut = {
  enabled: true,
  items: [
    stored({}, 9),
    stored(
      {
        item_id: "fed:1",
        category: "macro",
        source: "fed",
        official: true,
        symbols: [],
        headline: "Fed holds rates",
        url: "https://www.federalreserve.gov/x",
      },
      undefined,
    ),
    stored(
      {
        item_id: "x:2",
        headline: "<img src=x onerror=alert(1)>",
        url: "javascript:alert(1)",
      },
      3,
    ),
  ],
};

const ALERTS: AlertListOut = {
  enabled: true,
  alerts: [
    {
      alert_id: 1,
      item_id: "alpaca:1",
      score: 9,
      action: "meeting",
      note: "",
      at: "2026-12-04T15:01:00Z",
      meeting_id: "m-77",
    },
  ],
  items: { "alpaca:1": stored({}, 9) },
};

const SOURCES: SourcesOut = {
  enabled: true,
  sources: [
    {
      name: "alpaca",
      state: "ok",
      note: "",
      items_seen: 12,
      newest_item_at: null,
      median_latency_s: 4.4,
      last_error: null,
    },
    {
      name: "sec_edgar",
      state: "off",
      note: "needs a contact in newswatch.yaml",
      items_seen: 0,
      newest_item_at: null,
      median_latency_s: null,
      last_error: null,
    },
  ],
};

function entry(
  id: string,
  headline: string,
  why: BriefingOut["waiting"][number]["reason_queued"],
  meeting: string | null = null,
): BriefingOut["waiting"][number] {
  const base = stored({ item_id: id, headline }, 6);
  return {
    item: base.item,
    score: 6,
    scope: "symbol",
    direction: "bearish",
    urgency: "today",
    affected_symbols: ["ACME"],
    reason: "A supplier warns.",
    reason_queued: why,
    created_at: "2026-12-04T15:02:00Z",
    consumed_by_meeting_id: meeting,
    consumed_at: meeting ? "2026-12-04T16:00:00Z" : null,
  };
}

const BRIEFING: BriefingOut = {
  enabled: true,
  waiting: [
    entry("w:1", "Supplier warns on delays", "blocked_cap"),
    entry("w:2", "<b>Bold</b> mid-score note", "below_threshold"),
  ],
  consumed: [entry("c:1", "Already briefed story", "not_urgent", "m-42")],
};

function show() {
  return render(<NewsPage />);
}

describe("NewsPage", () => {
  beforeEach(() => {
    mocks.news.mockResolvedValue(ITEMS);
    mocks.newsAlerts.mockResolvedValue(ALERTS);
    mocks.newsSources.mockResolvedValue(SOURCES);
    mocks.newsBriefing.mockResolvedValue(BRIEFING);
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("lists items, alerts and source health", async () => {
    show();
    expect(await screen.findByText("Fed holds rates")).toBeTruthy();
    expect(screen.getAllByText("Acme recalls its flagship").length).toBe(2);
    expect(screen.getByText("Meeting started")).toBeTruthy();
    expect(screen.getByText("Meeting m-77")).toBeTruthy();
    expect(screen.getByText("sec_edgar")).toBeTruthy();
    expect(screen.getByText(/median delay 4s/)).toBeTruthy();
    expect(screen.getByText("Not rated")).toBeTruthy();
  });

  it("shows outside text as plain text and links only https", async () => {
    show();
    const hostile = await screen.findByText("<img src=x onerror=alert(1)>");
    expect(hostile.closest("a")).toBeNull();
    expect(document.querySelector("img")).toBeNull();
    const fed = screen.getByText("Fed holds rates").closest("a");
    expect(fed?.getAttribute("href")).toBe("https://www.federalreserve.gov/x");
    expect(fed?.getAttribute("rel")).toContain("noopener");
  });

  it("asks only for rated items when the filter is on", async () => {
    show();
    await screen.findByText("Fed holds rates");
    await userEvent.click(screen.getByLabelText("Rated 7 or more"));
    await waitFor(() => expect(mocks.news).toHaveBeenLastCalledWith(7));
  });

  it("lists what waits for the next meeting and what a meeting showed", async () => {
    show();
    expect(
      await screen.findByText("Waiting for the next meeting"),
    ).toBeTruthy();
    expect(screen.getByText("Supplier warns on delays")).toBeTruthy();
    expect(screen.getByText("Held back: daily limit")).toBeTruthy();
    expect(screen.getByText("Below the alert score")).toBeTruthy();
    expect(screen.getByText("Already briefed story")).toBeTruthy();
    expect(screen.getByText("Shown in meeting m-42")).toBeTruthy();
    expect(screen.getByText("Already shown to meetings")).toBeTruthy();
  });

  it("shows queued text as plain text", async () => {
    show();
    const hostile = await screen.findByText("<b>Bold</b> mid-score note");
    expect(hostile.querySelector("b")).toBeNull();
  });

  it("says when nothing waits", async () => {
    mocks.newsBriefing.mockResolvedValue({
      enabled: true,
      waiting: [],
      consumed: [],
    });
    show();
    expect(await screen.findByText("Nothing is waiting.")).toBeTruthy();
    expect(screen.queryByText("Already shown to meetings")).toBeNull();
  });

  it("words the briefing states", async () => {
    show();
    expect(
      await screen.findByText("Waiting for the next meeting"),
    ).toBeTruthy();
    expect(screen.getByText("Held back: daily limit")).toBeTruthy();
    expect(screen.getByText("Shown in meeting m-42")).toBeTruthy();
  });

  it("says when the monitor is switched off", async () => {
    mocks.news.mockResolvedValue({ enabled: false, items: [] });
    mocks.newsAlerts.mockResolvedValue({
      enabled: false,
      alerts: [],
      items: {},
    });
    mocks.newsSources.mockResolvedValue({ enabled: false, sources: [] });
    mocks.newsBriefing.mockResolvedValue({
      enabled: false,
      waiting: [],
      consumed: [],
    });
    show();
    expect(await screen.findByText(/switched off/)).toBeTruthy();
    expect(screen.queryByText("Latest items")).toBeNull();
  });

  it("shows an error from the server", async () => {
    mocks.news.mockRejectedValue(new Error("boom"));
    show();
    expect(await screen.findByText("boom")).toBeTruthy();
  });

  it("words the alerts", async () => {
    show();
    expect(await screen.findByText("What woke the room")).toBeTruthy();
    expect(screen.getByText("Meeting started")).toBeTruthy();
    expect(screen.getAllByText("Stock").length).toBeGreaterThan(0);
  });
});
