import { describe, expect, it } from "vitest";
import type { Event } from "../api/types.gen";
import { i18n } from "../i18n";
import { meetingAgenda, SYMBOLS_STEP } from "./agendaModel";
import { stageName } from "./stageNames";

let seq = 0;
const status = (
  stage: string,
  symbol: string | null = null,
  extra: object = {},
): Event =>
  ({
    meeting_id: "m1",
    seq: ++seq,
    at: `2026-12-17T13:30:${String(seq).padStart(2, "0")}Z`,
    sender: "system",
    type: "status",
    symbol,
    decision_id: null,
    parent_seq: null,
    content: { stage, roles: [], ...extra },
  }) as Event;

const MEETING = [
  status("manager_open"),
  status("list_review"),
  status("analysts", "CMCSA"),
  status("debate", "CMCSA"),
  status("analysts", "DAL"),
  status("risk_debate", "DAL", { skipped: true }),
];

describe("meetingAgenda", () => {
  it("folds the per-symbol stages into one step with the current symbol", () => {
    const agenda = meetingAgenda(MEETING, {
      live: true,
      symbols: ["CMCSA", "DAL", "XLC"],
    });
    expect(agenda.steps.map((s) => [s.id, s.state])).toEqual([
      ["manager_open", "done"],
      ["list_review", "done"],
      [SYMBOLS_STEP, "now"],
      ["manager_close", "todo"],
    ]);
    expect(agenda.topic).toEqual({
      symbol: "DAL",
      i: 2,
      n: 3,
      stage: "risk_debate",
    });
    expect(agenda.steps[0]?.at).toBe(MEETING[0]?.at);
  });

  it("lists the core ETF review between the opening and the list", () => {
    const events = [
      status("manager_open"),
      status("core_etf"),
      status("list_review"),
    ];
    const agenda = meetingAgenda(events, { live: true });
    expect(agenda.steps.map((s) => [s.id, s.state])).toEqual([
      ["manager_open", "done"],
      ["core_etf", "done"],
      ["list_review", "now"],
      [SYMBOLS_STEP, "todo"],
      ["manager_close", "todo"],
    ]);
  });

  it("counts the list round with the symbols and ends at the close", () => {
    const events = [
      ...MEETING,
      status("list_round", null, { round: 2, stopped: "done" }),
      status("manager_close"),
    ];
    const agenda = meetingAgenda(events, { live: true });
    expect(agenda.steps.map((s) => s.id)).toEqual([
      "manager_open",
      "list_review",
      SYMBOLS_STEP,
      "manager_close",
    ]);
    expect(agenda.steps.at(-1)?.state).toBe("now");
  });

  it("marks reached steps done in a replay", () => {
    const agenda = meetingAgenda(MEETING, { live: false });
    expect(agenda.steps.map((s) => s.state)).toEqual([
      "done",
      "done",
      "done",
      "todo",
    ]);
  });

  it("lists an unknown meeting-level stage where it happens", () => {
    const agenda = meetingAgenda([status("manager_open"), status("warmup")], {
      live: true,
    });
    expect(agenda.steps.map((s) => s.id)).toContain("warmup");
  });
});

describe("stageName", () => {
  it("never shows a raw stage id", () => {
    expect(stageName("list_round", i18n)).toBe("List round");
    for (const id of [
      "manager_open",
      "list_review",
      "analysts",
      "debate",
      "research_manager",
      "trader",
      "risk_debate",
      "portfolio_manager",
      "manager_report",
      "countdown",
      "execution",
      "manager_followup",
      "manager_close",
    ]) {
      expect(stageName(id, i18n)).not.toContain("_");
    }
  });
});
