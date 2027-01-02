// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type {
  Event,
  MeetingOut,
  PortfolioOut,
  ServerMessage,
  SummaryOut,
} from "../api/types.gen";
import { DemoApp } from "./DemoApp";
import raw from "./recording.json";
import { DEMO_NOTE, DemoServer, demoSocket, type Recording } from "./server";

// The chart draws on a canvas, which jsdom does not have.
vi.mock("../components/KlineChart", () => ({ KlineChart: () => null }));

const recording = raw as unknown as Recording;
const START = Date.parse("2027-02-01T10:00:00Z");
const total = recording.events.length;

beforeEach(() => {
  vi.useFakeTimers({ now: START });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const read = async <T,>(response: Response) => (await response.json()) as T;

test("the meeting is live first and finished after its last event", async () => {
  const server = new DemoServer(recording, START);
  const meetings = async () =>
    (await read<MeetingOut[]>(server.handle("/api/meetings", "GET")))[0];
  expect((await meetings())?.status).toBe("running");
  expect(server.eventsSoFar()).toHaveLength(0);
  vi.setSystemTime(START + 20_000);
  const midway = server.eventsSoFar().length;
  expect(midway).toBeGreaterThan(0);
  expect(midway).toBeLessThan(total);
  vi.setSystemTime(START + 120_000);
  expect((await meetings())?.status).toBe("finished");
  expect(server.eventsSoFar()).toHaveLength(total);
});

test("the socket sends every event once, in order, then an empty snapshot", () => {
  const Socket = demoSocket(new DemoServer(recording, START));
  const socket = new Socket();
  const got: ServerMessage[] = [];
  socket.onmessage = (m) => got.push(JSON.parse(m.data) as ServerMessage);
  vi.advanceTimersByTime(120_000);
  const events = got.flatMap((m): Event[] =>
    m.type === "event" ? [m.event] : [],
  );
  expect(events.map((e) => e.seq)).toEqual(recording.events.map((e) => e.seq));
  expect(got[0]).toMatchObject({ type: "snapshot", running: [{}] });
  expect(got.at(-1)).toEqual({ type: "snapshot", running: [] });
  socket.close();
});

test("nothing can be changed, and the visitor is told why", async () => {
  const server = new DemoServer(recording, START);
  for (const [path, method] of [
    ["/api/config/risk", "PUT"],
    ["/api/meetings", "POST"],
    ["/api/lessons/1", "DELETE"],
  ] as const) {
    const response = server.handle(path, method);
    expect(response.status).toBe(403);
    expect(await read(response)).toEqual({ detail: DEMO_NOTE });
  }
});

test("the recording holds no local paths, headlines or article links", () => {
  const text = JSON.stringify(recording);
  expect(/[A-Z]:[\\/]|\/home\/|\/Users\//.test(text)).toBe(false);
  // toBe(false), so a failure does not print the whole recording.
  const events = JSON.stringify(recording.events);
  expect(/"(summary|url)":"/.test(events)).toBe(false);
});

test("the made-up holdings agree with the top bar", () => {
  const { get } = recording;
  const portfolio = get["/api/portfolio"] as PortfolioOut;
  const summary = get["/api/summary"] as SummaryOut;
  expect(portfolio.holdings.length).toBeGreaterThan(0);
  expect(summary.net_pnl_usd).toBe(portfolio.net_usd);
  expect(summary.equity_usd).toBe(portfolio.equity_usd);
});

test("the page opens the live meeting on its own", async () => {
  const server = new DemoServer(recording, START);
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) =>
    server.handle(path, init?.method ?? "GET"),
  );
  vi.stubGlobal("WebSocket", demoSocket(server));
  render(<DemoApp />);
  await act(() => vi.advanceTimersByTimeAsync(20_000));
  expect(screen.getByRole("link", { name: "Get it on GitHub" })).toBeTruthy();
  expect(screen.getByTestId("room-mode").textContent).toMatch(/live/i);
  expect(document.body.textContent).toContain("Demo rule");
});
