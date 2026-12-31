import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Event, EventType, RolesOut } from "../api/types.gen";
import { ChatPanel } from "./ChatPanel";
import { MessageInput } from "./MessageInput";
import { RolePanel } from "./RolePanel";

afterEach(cleanup);

const roles: RolesOut = {
  roles: [
    {
      id: "manager",
      display_name: "Manager",
      kind: "llm",
      model: "m",
      mcp_servers: [],
      skills: [],
    },
    {
      id: "trader",
      display_name: "Trader",
      kind: "llm",
      model: "m",
      mcp_servers: ["broker-readonly"],
      skills: ["rating-to-position"],
    },
    {
      id: "sentiment_analyst",
      display_name: "Sentiment Analyst",
      kind: "llm",
      model: "m",
      mcp_servers: ["social"],
      skills: [],
    },
    {
      id: "execution",
      display_name: "Execution",
      kind: "code",
      model: null,
      mcp_servers: ["broker-trading"],
      skills: [],
    },
  ],
  meetings: {
    premarket: ["execution", "manager", "sentiment_analyst", "trader"],
    lite: ["execution", "manager", "trader"],
  },
};

let seq = 0;
function event(
  type: EventType,
  sender: string,
  content: Record<string, unknown>,
): Event {
  seq += 1;
  return {
    meeting_id: "m-1",
    seq,
    at: "2026-11-18T20:00:00Z",
    sender,
    type,
    symbol: "NVDA",
    decision_id: null,
    parent_seq: null,
    content,
  };
}

describe("ChatPanel", () => {
  it("shows whom the manager called in and why", () => {
    const events: Event[] = [
      event("invitation", "manager", {
        stage: "analysts",
        attending: ["technical_analyst", "sentiment_analyst"],
        invited: ["sentiment_analyst"],
        pinned: [],
        ignored: [],
        capped: [],
        reason: "meme stock today",
        fallback: false,
      }),
      event("invitation", "manager", {
        stage: "debate",
        attending: [],
        invited: [],
        pinned: [],
        ignored: [],
        capped: [],
        reason: "checkpoint failed (TimeoutError); core roles only",
        fallback: true,
      }),
      event("status", "system", { stage: "debate", roles: [], skipped: true }),
    ];
    render(<ChatPanel events={events} roles={roles} isLive={false} />);
    expect(screen.getByText(/Sentiment Analyst/)).toBeTruthy();
    expect(screen.getByText(/meme stock today/)).toBeTruthy();
    expect(screen.getByText(/called nobody in/)).toBeTruthy();
    expect(screen.getByText(/default list/)).toBeTruthy();
    expect(screen.getByText(/skipped/)).toBeTruthy();
  });

  it("marks each claim and debater with a stance icon", () => {
    const events: Event[] = [
      event("speech", "sentiment_analyst", {
        text: "View: bullish.",
        view: "bullish",
        claims: [
          { text: "Beat on revenue.", sources: ["a"], stance: "bullish" },
          { text: "Debt is heavy.", sources: ["b"], stance: "bearish" },
          { text: "Report is due Friday.", sources: ["c"] },
        ],
      }),
      event("speech", "bear_researcher", { text: "Too extended." }),
    ];
    render(<ChatPanel events={events} roles={roles} isLive={false} />);
    expect(screen.getByText("Beat on revenue.")).toBeTruthy();
    expect(
      screen.getAllByRole("img", { name: "Supports buying" }),
    ).toHaveLength(2);
    expect(
      screen.getAllByRole("img", { name: "Argues against buying" }),
    ).toHaveLength(2);
    expect(screen.getAllByRole("img", { name: "Neutral" })).toHaveLength(1);
  });

  it("renders each event type", () => {
    const events: Event[] = [
      event("status", "manager", { stage: "analysts", roles: ["trader"] }),
      event("speech", "trader", { text: "Momentum is strong." }),
      event("user_message", "user", { text: "why now?", mention: null }),
      event("decision", "trader", {
        rating: "buy",
        target_weight_pct: "0.20",
        rationale: "trend",
        confidence: "0.6",
      }),
      event("modification", "manager", {
        proposed: { symbol: "NVDA", field: "cancel", value: null },
      }),
      event("countdown", "manager", { seconds: 30, state: "started" }),
      event("order_status", "execution", {
        status: "filled",
        order_id: "o-1",
        reasons: [],
      }),
      event("absence", "news_analyst", { reason: "TimeoutError" }),
      event("error", "system", { message: "there is no role called @ghost" }),
      event("tool_call", "trader", { tool: "get_quote" }),
    ];
    render(<ChatPanel events={events} roles={roles} isLive={false} />);
    expect(screen.getByText("Momentum is strong.")).toBeTruthy();
    expect(screen.getByText("why now?")).toBeTruthy();
    expect(screen.getByText(/BUY/)).toBeTruthy();
    expect(screen.getByText(/20\.0%/)).toBeTruthy();
    expect(screen.getByText(/cancel/i)).toBeTruthy();
    expect(screen.getByText(/countdown/i)).toBeTruthy();
    expect(screen.getByText(/filled/)).toBeTruthy();
    expect(screen.getByText(/TimeoutError/)).toBeTruthy();
    expect(screen.getByText(/@ghost/)).toBeTruthy();
    expect(screen.getByText(/tool call: get_quote/)).toBeTruthy();
    expect(screen.getByText(/Analyst reports/)).toBeTruthy();
  });
});

describe("MessageInput", () => {
  it("suggests roles after @", () => {
    const onSend = vi.fn();
    render(
      <MessageInput
        roles={roles.roles}
        disabled={false}
        placeholder="Say something"
        onSend={onSend}
      />,
    );
    const input = screen.getByPlaceholderText(
      "Say something",
    ) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "@tra" } });
    fireEvent.click(screen.getByRole("button", { name: /Trader/ }));
    expect(input.value).toBe("@trader ");
    fireEvent.change(input, { target: { value: "@trader why?" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);
    expect(onSend).toHaveBeenCalledWith("@trader why?");
    expect(input.value).toBe("");
  });

  it("does not send empty text", () => {
    const onSend = vi.fn();
    render(
      <MessageInput
        roles={roles.roles}
        disabled={false}
        placeholder="Say"
        onSend={onSend}
      />,
    );
    fireEvent.submit(
      screen.getByPlaceholderText("Say").closest("form") as HTMLFormElement,
    );
    expect(onSend).not.toHaveBeenCalled();
  });
});

describe("RolePanel", () => {
  it("greys roles absent from the meeting kind", () => {
    render(
      <RolePanel roles={roles} meetingKind="lite" speaking={["trader"]} />,
    );
    const sentiment = screen.getByText("Sentiment Analyst").closest("li");
    const trader = screen.getByText("Trader").closest("li");
    expect(sentiment?.getAttribute("data-absent")).toBe("true");
    expect(trader?.getAttribute("data-absent")).toBe("false");
    expect(trader?.getAttribute("data-speaking")).toBe("true");
    expect(screen.getByText("broker-trading")).toBeTruthy();
  });
});

describe("changes waiting for confirmation", () => {
  const waiting = event("modification", "manager", {
    awaiting_confirmation: { symbol: "NVDA", field: "rating", value: "buy" },
    source_seq: 7,
  });

  it("offers Confirm and Dismiss and reports the answer", () => {
    const onConfirm = vi.fn();
    render(
      <ChatPanel
        events={[waiting]}
        roles={roles}
        isLive={true}
        onConfirm={onConfirm}
      />,
    );
    expect(screen.getByText(/NVDA rating/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(onConfirm.mock.calls).toEqual([
      [7, true],
      [7, false],
    ]);
  });

  it("shows answered changes as text without buttons", () => {
    const events = [
      event("modification", "manager", {
        dismissed: { symbol: "NVDA", field: "rating", value: "buy" },
        source_seq: 7,
      }),
      event("modification", "manager", {
        lapsed: { symbol: "NVDA", field: "rating", value: "buy" },
        source_seq: 8,
        reason: "not confirmed before the order step",
      }),
    ];
    render(<ChatPanel events={events} roles={roles} isLive={false} />);
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(screen.getByText(/Change dismissed/)).toBeTruthy();
    expect(screen.getByText(/Change lapsed/)).toBeTruthy();
  });
});
