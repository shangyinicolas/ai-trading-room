import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { MeetingOut, RolesOut } from "../api/types.gen";
import { ChatPanel } from "./ChatPanel";
import { HistoryPanel } from "./HistoryPanel";
import { MessageInput } from "./MessageInput";
import { splitMeetings } from "./meetings";
import { initials, RoleAvatar } from "./RoleAvatar";
import { RolePanel } from "./RolePanel";

afterEach(cleanup);

function meeting(id: string, startedAt: string): MeetingOut {
  return {
    meeting_id: id,
    kind: "premarket",
    trigger: "manual",
    symbols: ["SPY"],
    status: "finished",
    started_at: startedAt,
    ended_at: null,
  };
}

// 2026-11-19 10:00 in New York (15:00 UTC).
const NOW = new Date("2026-11-19T15:00:00Z");

describe("splitMeetings", () => {
  it("keeps the current New York day and groups earlier days, newest first", () => {
    const split = splitMeetings(
      [
        meeting("today-late", "2026-11-19T14:00:00Z"),
        // 00:30 Sydney on the 20th is still the 19th in New York.
        meeting("today-early", "2026-11-19T13:30:00Z"),
        meeting("yesterday", "2026-11-18T20:00:00Z"),
        meeting("older", "2026-11-17T13:30:00Z"),
        // 02:00 UTC on the 19th is the 18th in New York.
        meeting("yesterday-night", "2026-11-19T02:00:00Z"),
      ],
      NOW,
    );
    expect(split.today.map((m) => m.meeting_id)).toEqual([
      "today-late",
      "today-early",
    ]);
    expect(split.earlier.map((d) => d.day)).toEqual([
      "2026-11-18",
      "2026-11-17",
    ]);
    expect(split.earlier[0]?.meetings.map((m) => m.meeting_id)).toEqual([
      "yesterday-night",
      "yesterday",
    ]);
  });
});

describe("HistoryPanel", () => {
  it("shows collapsed days and opens a meeting", () => {
    const onSelect = vi.fn();
    const split = splitMeetings(
      [
        meeting("a", "2026-11-18T14:00:00Z"),
        meeting("b", "2026-11-18T15:00:00Z"),
        meeting("c", "2026-11-17T14:00:00Z"),
      ],
      NOW,
    );
    render(
      <HistoryPanel days={split.earlier} selected={null} onSelect={onSelect} />,
    );
    expect(screen.getByText("2026-11-18 (2)")).toBeTruthy();
    expect(screen.getByText("2026-11-17 (1)")).toBeTruthy();
    expect(screen.queryAllByRole("button", { name: /SPY/ })).toHaveLength(0);
    fireEvent.click(screen.getByText("2026-11-17 (1)"));
    fireEvent.click(screen.getByRole("button", { name: /SPY/ }));
    expect(onSelect).toHaveBeenCalledWith("c");
  });

  it("says when there is no history", () => {
    render(<HistoryPanel days={[]} selected={null} onSelect={vi.fn()} />);
    expect(screen.getByText("No earlier meetings.")).toBeTruthy();
  });
});

describe("RoleAvatar", () => {
  it("abbreviates role names", () => {
    expect(initials("Technical Analyst")).toBe("TA");
    expect(initials("Aggressive Risk Debater")).toBe("AR");
    expect(initials("Manager")).toBe("MA");
  });

  it("is a button that mentions the role", () => {
    const onMention = vi.fn();
    render(
      <RoleAvatar
        roleId="bull_researcher"
        name="Bull Researcher"
        onMention={onMention}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "@Bull Researcher" }));
    expect(onMention).toHaveBeenCalledWith("bull_researcher");
  });
});

const ROLES: RolesOut = {
  roles: [
    {
      id: "technical_analyst",
      display_name: "Technical Analyst",
      kind: "llm",
      model: "m",
      mcp_servers: [],
      skills: [],
    },
  ],
  meetings: { premarket: ["technical_analyst"] },
};

describe("mentions", () => {
  it("clicking a role in the panel mentions it", () => {
    const onMention = vi.fn();
    render(
      <RolePanel
        roles={ROLES}
        meetingKind={null}
        speaking={[]}
        onMention={onMention}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "@Technical Analyst" }));
    expect(onMention).toHaveBeenCalledWith("technical_analyst");
  });

  it("clicking a speaker's avatar in the chat mentions it", () => {
    const onMention = vi.fn();
    render(
      <ChatPanel
        roles={ROLES}
        isLive
        onMention={onMention}
        events={[
          {
            meeting_id: "m",
            seq: 1,
            at: "2026-11-19T14:00:00Z",
            sender: "technical_analyst",
            type: "speech",
            symbol: "SPY",
            decision_id: null,
            parent_seq: null,
            content: { text: "hello" },
          },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "@Technical Analyst" }));
    expect(onMention).toHaveBeenCalledWith("technical_analyst");
  });

  it("an inserted mention is appended to what was typed and focused", () => {
    const { rerender } = render(
      <MessageInput
        roles={[]}
        disabled={false}
        placeholder="Say"
        onSend={vi.fn()}
        insert={null}
      />,
    );
    const input = screen.getByPlaceholderText("Say") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "what do you think" } });
    rerender(
      <MessageInput
        roles={[]}
        disabled={false}
        placeholder="Say"
        onSend={vi.fn()}
        insert={{ text: "@technical_analyst ", nonce: 1 }}
      />,
    );
    expect(input.value).toBe("what do you think @technical_analyst ");
    expect(document.activeElement).toBe(input);
  });
});
