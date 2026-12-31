import type {
  ClientMessage,
  Event,
  MeetingOut,
  ServerMessage,
} from "../api/types.gen";

/** What one demo meeting looked like to the page: every GET, and its events. */
export interface Recording {
  get: Record<string, unknown>;
  events: Event[];
}

export const DEMO_NOTE =
  "This is a recorded demo, so nothing can be changed here. Install it to talk to the roles and change settings.";

const TICK_MS = 100;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/**
 * Stands in for the backend in the online demo. The recorded meeting plays as
 * if it had started at `startMs`, at its real pace, so every page works
 * unchanged: live first, then as a finished meeting.
 */
export class DemoServer {
  readonly meeting: MeetingOut;
  private readonly recording: Recording;
  private readonly events: Event[];
  private readonly endMs: number;

  constructor(recording: Recording, startMs: number) {
    const [recorded] = recording.get["/api/meetings"] as MeetingOut[];
    if (recorded === undefined) throw new Error("the recording has no meeting");
    const shift = startMs - Date.parse(recorded.started_at);
    const move = (at: string) => new Date(Date.parse(at) + shift).toISOString();
    this.recording = recording;
    this.events = recording.events.map((e) => ({ ...e, at: move(e.at) }));
    this.endMs = Date.parse(recorded.ended_at ?? "") + shift;
    this.meeting = {
      ...recorded,
      started_at: move(recorded.started_at),
      ended_at: new Date(this.endMs).toISOString(),
    };
  }

  isRunning(): boolean {
    return Date.now() < this.endMs;
  }

  /** The events that have happened by now, after `afterSeq`. */
  eventsSoFar(afterSeq = 0): Event[] {
    const now = Date.now();
    return this.events.filter(
      (e) => e.seq > afterSeq && Date.parse(e.at) <= now,
    );
  }

  private meetingNow(): MeetingOut {
    return this.isRunning()
      ? { ...this.meeting, status: "running", ended_at: null }
      : this.meeting;
  }

  handle(path: string, method: string): Response {
    const url = new URL(path, "http://demo");
    if (url.pathname === "/api/login" || url.pathname === "/api/logout")
      return json({ logged_in: url.pathname === "/api/login" });
    if (method !== "GET") return json({ detail: DEMO_NOTE }, 403);
    const meetingPath = `/api/meetings/${this.meeting.meeting_id}`;
    if (url.pathname === "/api/meetings") return json([this.meetingNow()]);
    if (url.pathname === meetingPath)
      return json({
        ...(this.recording.get[meetingPath] as object),
        ...this.meetingNow(),
      });
    if (url.pathname === `${meetingPath}/events`)
      return json(
        this.eventsSoFar(Number(url.searchParams.get("after_seq") ?? 0)),
      );
    if (url.pathname.startsWith("/api/config/history/")) return json([]);
    const body =
      this.recording.get[url.pathname + url.search] ??
      this.recording.get[url.pathname];
    return body === undefined
      ? json({ detail: "This page is not part of the demo." }, 404)
      : json(body);
  }
}

/** The part of WebSocket the page uses, fed by the recording. */
export function demoSocket(server: DemoServer) {
  return class DemoSocket {
    static readonly OPEN = 1;
    readyState = 0;
    onopen: (() => void) | null = null;
    onmessage: ((message: { data: string }) => void) | null = null;
    onclose: (() => void) | null = null;
    private seen = 0;
    private wasRunning = false;
    private timer: ReturnType<typeof setInterval> | undefined;

    constructor() {
      this.timer = setInterval(() => this.tick(), TICK_MS);
    }

    private emit(message: ServerMessage) {
      this.onmessage?.({ data: JSON.stringify(message) });
    }

    private snapshot() {
      this.wasRunning = server.isRunning();
      this.emit({
        type: "snapshot",
        running: this.wasRunning
          ? [{ meeting_id: server.meeting.meeting_id, last_seq: this.seen }]
          : [],
      });
    }

    private tick() {
      if (this.readyState === 0) {
        this.readyState = 1;
        this.onopen?.();
        this.snapshot();
      }
      for (const event of server.eventsSoFar(this.seen)) {
        this.seen = event.seq;
        this.emit({ type: "event", event });
      }
      if (this.wasRunning && !server.isRunning()) this.snapshot();
    }

    send(raw: string) {
      const message = JSON.parse(raw) as ClientMessage;
      if (message.type === "catch_up")
        this.emit({
          type: "catch_up",
          meeting_id: message.meeting_id,
          events: server.eventsSoFar(message.after_seq),
        });
      else this.emit({ type: "error", message: DEMO_NOTE });
    }

    close() {
      clearInterval(this.timer);
      this.readyState = 3;
      this.onclose?.();
    }
  };
}

/** Answers the page's own requests from the recording; nothing leaves the browser. */
export function installDemo(recording: Recording): void {
  // A moment to look around before the first word.
  const server = new DemoServer(recording, Date.now() + 500);
  window.fetch = async (input, init) =>
    server.handle(
      input instanceof Request ? input.url : String(input),
      init?.method ?? "GET",
    );
  window.WebSocket = demoSocket(server) as unknown as typeof WebSocket;
}
