import type {
  AlertListOut,
  AskOut,
  AttendanceOut,
  BriefingOut,
  ConfigOverviewOut,
  ConfigVersionOut,
  CostsOut,
  Event,
  FieldError,
  KindAttendanceOut,
  Loosening,
  MeetingDetailOut,
  MeetingOut,
  NewsListOut,
  PortfolioOut,
  PromptOut,
  ProposalOut,
  ReflectionsOut,
  RolesOut,
  ScheduleTodayOut,
  SourcesOut,
  StartedReflectionOut,
  StartMeetingOut,
  StrategiesOut,
  SummaryOut,
  TrackRecordOut,
  WatchlistOut,
} from "./types.gen";

export class UnauthorizedError extends Error {}

/** Only a 401 ends the session; network blips and 5xx keep the user in. */
export function isLoggedOut(error: unknown): boolean {
  return error instanceof UnauthorizedError;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (response.status === 401) {
    throw new UnauthorizedError("log in first");
  }
  if (!response.ok) {
    let detail = "";
    try {
      const body = (await response.json()) as { detail?: unknown };
      detail = typeof body.detail === "string" ? body.detail : "";
    } catch {
      // not JSON: keep the status alone
    }
    throw new Error(detail || `${path} failed: ${response.status}`);
  }
  return (await response.json()) as T;
}

function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, { method: "POST", body: JSON.stringify(body) });
}

/** A save either lands, needs the loosening confirmed, or names bad values. */
export type SaveResult =
  | { kind: "saved" }
  | { kind: "loosening"; loosenings: Loosening[] }
  | { kind: "invalid"; errors: FieldError[] };

async function save(
  path: string,
  method: string,
  body: unknown,
): Promise<SaveResult> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.status === 401) throw new UnauthorizedError("log in first");
  if (response.ok) return { kind: "saved" };
  let parsed: {
    loosenings?: Loosening[];
    errors?: FieldError[];
    detail?: unknown;
  } = {};
  try {
    parsed = (await response.json()) as typeof parsed;
  } catch {
    // not JSON: fall through to a plain error
  }
  if (response.status === 409 && parsed.loosenings) {
    return { kind: "loosening", loosenings: parsed.loosenings };
  }
  if (response.status === 422 && parsed.errors) {
    return { kind: "invalid", errors: parsed.errors };
  }
  const detail = typeof parsed.detail === "string" ? parsed.detail : "";
  return {
    kind: "invalid",
    errors: [
      { field: "", message: detail || `${path} failed: ${response.status}` },
    ],
  };
}

/** A new analyst role from the roles page. */
export interface NewRoleIn {
  id: string;
  display_name: string;
  description: string;
  model: string;
  prompt_text: string;
  mcp_servers: string[];
  skills: string[];
}

const configPath = (part: string) => `/api/config/${encodeURIComponent(part)}`;

export const api = {
  login: (password: string) =>
    post<{ logged_in: boolean }>("/api/login", { password }),
  logout: () => post<{ logged_in: boolean }>("/api/logout", {}),
  me: () => request<{ logged_in: boolean }>("/api/me"),
  meetings: () => request<MeetingOut[]>("/api/meetings"),
  meeting: (id: string) =>
    request<MeetingDetailOut>(`/api/meetings/${encodeURIComponent(id)}`),
  events: (id: string, afterSeq = 0) =>
    request<Event[]>(
      `/api/meetings/${encodeURIComponent(id)}/events?after_seq=${afterSeq}`,
    ),
  roles: () => request<RolesOut>("/api/roles"),
  summary: () => request<SummaryOut>("/api/summary"),
  startMeeting: (kind: string) =>
    post<StartMeetingOut>("/api/meetings", { kind }),
  trackRecord: () => request<TrackRecordOut>("/api/track-record"),
  strategies: () => request<StrategiesOut>("/api/strategies"),
  costs: (window: CostsOut["window"]) =>
    request<CostsOut>(`/api/costs?window=${window}`),
  portfolio: () => request<PortfolioOut>("/api/portfolio"),
  watchlist: () => request<WatchlistOut>("/api/watchlist"),
  seedWatchlist: () => post<WatchlistOut>("/api/watchlist/seed", {}),
  undoChange: (changeId: number) =>
    post<WatchlistOut>(`/api/watchlist/changes/${changeId}/undo`, {}),
  ask: (question: string) => post<AskOut>("/api/ask", { question }),
  config: () => request<ConfigOverviewOut>("/api/config"),
  saveConfig: (
    name: string,
    values: Record<string, unknown>,
    confirmLoosening = false,
  ) =>
    save(configPath(name), "PUT", {
      values,
      confirm_loosening: confirmLoosening,
    }),
  configHistory: (target: string) =>
    request<ConfigVersionOut[]>(
      `/api/config/history/${encodeURIComponent(target)}`,
    ),
  rollback: (versionId: number, confirmLoosening = false) =>
    save(`/api/config/rollback/${versionId}`, "POST", {
      confirm_loosening: confirmLoosening,
    }),
  prompt: (key: string) =>
    request<PromptOut>(`/api/config/prompts/${encodeURIComponent(key)}`),
  savePrompt: (key: string, text: string) =>
    request<PromptOut>(`/api/config/prompts/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify({ text }),
    }),
  attendance: () => request<AttendanceOut>("/api/attendance"),
  setPins: (kind: string, roles: string[]) =>
    request<KindAttendanceOut>(
      `/api/attendance/${encodeURIComponent(kind)}/pins`,
      { method: "PUT", body: JSON.stringify({ roles }) },
    ),
  addRole: (role: NewRoleIn) => save("/api/config/roles", "POST", role),
  deleteRole: (roleId: string) =>
    save(`/api/config/roles/${encodeURIComponent(roleId)}`, "DELETE", {}),
  restorePrompt: (key: string) =>
    request<PromptOut>(`/api/config/prompts/${encodeURIComponent(key)}`, {
      method: "DELETE",
    }),
  news: (minScore?: number) =>
    request<NewsListOut>(
      minScore === undefined ? "/api/news" : `/api/news?min_score=${minScore}`,
    ),
  newsAlerts: () => request<AlertListOut>("/api/news/alerts"),
  newsBriefing: () => request<BriefingOut>("/api/news/briefing"),
  newsSources: () => request<SourcesOut>("/api/news/sources"),
  reflections: () => request<ReflectionsOut>("/api/reflections"),
  scheduleToday: () => request<ScheduleTodayOut>("/api/schedule/today"),
  startReflection: () =>
    request<StartedReflectionOut>("/api/reflections", { method: "POST" }),
  acceptProposal: (id: number) =>
    request<ProposalOut>(`/api/reflections/proposals/${id}/accept`, {
      method: "POST",
    }),
  rejectProposal: (id: number) =>
    request<ProposalOut>(`/api/reflections/proposals/${id}/reject`, {
      method: "POST",
    }),
  deleteLesson: async (id: number): Promise<void> => {
    const response = await fetch(`/api/lessons/${id}`, {
      method: "DELETE",
      credentials: "same-origin",
    });
    if (response.status === 401) throw new UnauthorizedError("log in first");
    if (!response.ok)
      throw new Error(`delete lesson failed: ${response.status}`);
  },
};
