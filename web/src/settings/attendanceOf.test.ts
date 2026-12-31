import { describe, expect, it } from "vitest";
import type { AttendanceOut, KindAttendanceOut } from "../api/types.gen";
import { attendanceOf, pinsFor } from "./attendanceOf";

const bench = (id: string, stage: string, group = false) => ({
  id,
  display_name: id,
  description: "",
  stage,
  group,
});

const kind = (name: string, pins: string[]): KindAttendanceOut => ({
  kind: name,
  bench: [
    bench("fundamentals_analyst", "analysts"),
    bench("news_analyst", "analysts"),
    bench("bull_researcher", "debate", true),
    bench("bear_researcher", "debate", true),
  ],
  pins,
  review: null,
  history: [],
});

const ATTENDANCE: AttendanceOut = {
  core: ["manager", "technical_analyst", "trader"],
  max_analyst_invites: 3,
  deletable: [],
  kinds: [
    kind("premarket", ["news_analyst"]),
    kind("lite", ["news_analyst", "fundamentals_analyst"]),
  ],
};

const MEETINGS = {
  premarket: [
    "manager",
    "technical_analyst",
    "fundamentals_analyst",
    "news_analyst",
    "bull_researcher",
    "bear_researcher",
    "trader",
    "execution",
  ],
  lite: ["manager", "technical_analyst", "news_analyst", "trader"],
};

const mode = (id: string, roleKind = "llm") =>
  attendanceOf({ id, kind: roleKind }, ATTENDANCE, MEETINGS);

describe("attendanceOf", () => {
  it("core roles come to every meeting and cannot change", () => {
    expect(mode("manager")).toMatchObject({ mode: "always", editable: false });
  });

  it("a bench role pinned in every kind comes every time", () => {
    expect(mode("news_analyst")).toMatchObject({
      mode: "always",
      editable: true,
      mixed: false,
      benchKinds: ["premarket", "lite"],
    });
  });

  it("a bench role pinned in some kinds only is called in, and mixed", () => {
    expect(mode("fundamentals_analyst")).toMatchObject({
      mode: "on_call",
      mixed: true,
    });
    expect(mode("bull_researcher")).toMatchObject({
      mode: "on_call",
      mixed: false,
    });
  });

  it("a code role in a stage works in the background", () => {
    expect(mode("execution", "code")).toMatchObject({
      mode: "background",
      editable: false,
    });
  });

  it("a role in no stage never attends", () => {
    expect(mode("coach")).toMatchObject({ mode: "never", editable: false });
  });
});

describe("pinsFor", () => {
  it("pins and unpins one analyst in bench order", () => {
    const premarket = kind("premarket", ["news_analyst"]);
    expect(pinsFor(premarket, "fundamentals_analyst", true)).toEqual([
      "fundamentals_analyst",
      "news_analyst",
    ]);
    expect(pinsFor(premarket, "news_analyst", false)).toEqual([]);
  });

  it("pins and unpins a debate role with its group", () => {
    const premarket = kind("premarket", []);
    expect(pinsFor(premarket, "bear_researcher", true)).toEqual([
      "bull_researcher",
      "bear_researcher",
    ]);
    const pinned = kind("premarket", ["bull_researcher", "bear_researcher"]);
    expect(pinsFor(pinned, "bull_researcher", false)).toEqual([]);
  });

  it("leaves the pins alone for a role not on the bench", () => {
    const premarket = kind("premarket", ["news_analyst"]);
    expect(pinsFor(premarket, "trader", true)).toEqual(["news_analyst"]);
  });
});
