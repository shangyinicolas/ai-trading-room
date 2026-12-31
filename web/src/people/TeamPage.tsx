import {
  Check,
  History,
  Info,
  Layers,
  ListChecks,
  Plus,
  Users,
} from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type {
  AttendanceOut,
  ConfigOverviewOut,
  Event,
  MeetingOut,
  RolesOut,
} from "../api/types.gen";
import { text } from "../components/format";
import { useI18n } from "../i18n";
import { AttendancePanel } from "../roles/AttendancePanel";
import { BulkModel } from "../roles/BulkModel";
import { NewRoleForm } from "../roles/NewRoleForm";
import { RoleCard, type RoleValues } from "../roles/RoleCard";
import { ConfigHistory } from "../settings/ConfigHistory";
import { LoosenDialog } from "../settings/LoosenDialog";
import { useSave } from "../settings/useSave";
import type { View } from "../shell/nav";
import { type Zone, zoneOf } from "./look";
import { presence } from "./presence";
import { Drawer } from "./RoleDrawer";
import { type Member, type PersonState, ZoneCard } from "./ZoneCard";

const ZONES: Zone[] = [
  "analysis",
  "research",
  "trading",
  "risk",
  "management",
  "support",
];
const WIDE: Zone[] = ["analysis", "research"];
const FEED_LIMIT = 6;

type Panel = null | "add" | "bulk" | "attendance" | "history" | string;

function localDay(iso: string | Date): string {
  return new Date(iso).toLocaleDateString("en-CA");
}

interface FeedLine {
  key: string;
  at: string;
  sender: string;
  text: string;
}

interface Today {
  lines: FeedLine[];
  /** Events of the running meetings, for who took part (see presence). */
  liveEvents: Event[];
}

async function readToday(meetings: MeetingOut[]): Promise<Today> {
  const today = localDay(new Date());
  const recent = meetings
    .filter((m) => localDay(m.started_at) === today)
    .sort((a, b) => b.started_at.localeCompare(a.started_at))
    .slice(0, 3);
  const lines: FeedLine[] = [];
  const liveEvents: Event[] = [];
  for (const meeting of recent) {
    let events: Event[] = [];
    try {
      events = await api.events(meeting.meeting_id);
    } catch {
      continue;
    }
    const live = meeting.status === "running";
    for (const e of events) {
      if (live) liveEvents.push(e);
      if (e.type !== "speech" || typeof e.content.text !== "string") continue;
      lines.push({
        key: `${e.meeting_id}-${e.seq}`,
        at: e.at,
        sender: e.sender,
        text: text(e.content.text),
      });
    }
  }
  lines.sort((a, b) => b.at.localeCompare(a.at));
  return { lines: lines.slice(0, FEED_LIMIT), liveEvents };
}

function clock(iso: string, locale: string): string {
  return new Date(iso).toLocaleTimeString(locale, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** The team as an office floor: departments with their people, who is in the
 * meeting room, and everything the old roles page could edit. */
export default function TeamPage({
  onNavigate,
}: {
  onNavigate: (view: View) => void;
}) {
  const { t, word, locale } = useI18n();
  const [overview, setOverview] = useState<ConfigOverviewOut | null>(null);
  const [draft, setDraft] = useState<RoleValues[]>([]);
  const [original, setOriginal] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [attendance, setAttendance] = useState<AttendanceOut | null>(null);
  const [roles, setRoles] = useState<RolesOut | null>(null);
  const [meetings, setMeetings] = useState<MeetingOut[]>([]);
  const [feed, setFeed] = useState<FeedLine[]>([]);
  const [liveEvents, setLiveEvents] = useState<Event[]>([]);
  const [panel, setPanel] = useState<Panel>(null);

  const fail = useCallback(
    (e: unknown) => setError(e instanceof Error ? e.message : String(e)),
    [],
  );
  const load = useCallback(() => {
    api.attendance().then(setAttendance, fail);
    api.roles().then(setRoles, fail);
    api.config().then((next) => {
      const values = (next.groups.find((g) => g.name === "roles")?.values
        .roles ?? []) as RoleValues[];
      setOverview(next);
      setDraft(values);
      setOriginal(JSON.stringify(values));
    }, fail);
  }, [fail]);
  useEffect(load, [load]);

  useEffect(() => {
    let active = true;
    const poll = () =>
      api.meetings().then(
        (list) => {
          if (!active) return;
          setMeetings(list);
          readToday(list).then(
            (today) => {
              if (!active) return;
              setFeed(today.lines);
              setLiveEvents(today.liveEvents);
            },
            () => {},
          );
        },
        () => {},
      );
    // Once a minute, and only while the tab is showing.
    const tick = () => {
      if (!document.hidden) void poll();
    };
    void poll();
    const timer = setInterval(tick, 60_000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      active = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, []);

  const flow = useSave(load);
  const changed = JSON.stringify(draft) !== original;
  const options = overview?.options;
  const closePanel = useCallback(() => setPanel(null), []);

  const running = meetings.find((m) => m.status === "running");
  // The kind's stage roles (roles.meetings) include the bench, whom the
  // manager only calls in when needed: they are in the room when pinned or
  // when the meeting shows them taking part, otherwise at the door.
  const kindAttendance = attendance?.kinds.find(
    (k) => k.kind === running?.kind,
  );
  const present = presence({
    kindRoles: running ? (roles?.meetings[running.kind] ?? []) : [],
    bench: (kindAttendance?.bench ?? []).map((b) => b.id),
    pins: kindAttendance?.pins ?? [],
    events: liveEvents,
  });
  const inRoom = new Set(present.inRoom);
  const benchIds = new Set(kindAttendance?.bench.map((b) => b.id) ?? []);
  const stateOf = (id: string): PersonState =>
    inRoom.has(id) ? "meeting" : benchIds.has(id) ? "waiting" : "idle";

  const members: Record<Zone, Member[]> = {
    analysis: [],
    research: [],
    trading: [],
    risk: [],
    management: [],
    support: [],
  };
  for (const role of draft) {
    members[zoneOf(role.id)].push({
      id: role.id,
      name: word(role.id, role.display_name),
      model: role.kind === "code" ? t("code") : (role.model ?? ""),
      duty: role.description ?? "",
      state: stateOf(role.id),
    });
  }

  const saveButton = (
    <button
      type="button"
      disabled={!changed || flow.busy}
      onClick={() =>
        void flow.save((confirm) =>
          api.saveConfig("roles", { roles: draft }, confirm),
        )
      }
      className="min-h-11 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-fg hover:bg-accent-strong disabled:opacity-40"
    >
      {flow.busy ? t("saving") : t("saveRoles")}
    </button>
  );

  const notice = (
    <p className="mb-4 flex items-start gap-2 rounded-lg bg-info/10 px-3 py-2 text-xs text-info">
      <Info size={14} className="mt-px shrink-0" />
      {t("appliesNextMeeting")}
    </p>
  );

  const tool = (icon: ReactNode, label: string, target: Panel) => (
    <button
      type="button"
      onClick={() => setPanel(target)}
      className="flex min-h-11 items-center gap-1.5 rounded-lg border border-line px-3 py-2 text-sm text-muted hover:bg-surface-2 hover:text-fg"
    >
      {icon}
      {label}
    </button>
  );

  const selected =
    panel && !["add", "bulk", "attendance", "history"].includes(panel)
      ? draft.findIndex((r) => r.id === panel)
      : -1;
  const selectedRole = selected >= 0 ? draft[selected] : undefined;

  return (
    <div className="flex h-full flex-col bg-bg text-fg">
      <header className="flex flex-wrap items-center gap-2 border-b border-line-soft bg-surface/80 px-4 py-2.5">
        <h1 className="mr-2 flex items-center gap-2 text-sm font-semibold">
          <Users size={16} className="text-accent" />
          {t("navTeam")}
        </h1>
        {tool(<Plus size={14} />, t("teamAddRole"), "add")}
        {tool(<Layers size={14} />, t("bulkModel"), "bulk")}
        {tool(<ListChecks size={14} />, t("attendance"), "attendance")}
        {tool(<History size={14} />, t("historyTitle"), "history")}
        <span className="flex-1" />
        {flow.savedAt !== null && !changed && (
          <span className="flex items-center gap-1 text-xs text-up">
            <Check size={13} />
            {t("savedOk")}
          </span>
        )}
        {saveButton}
      </header>
      <main
        className="min-h-0 flex-1 overflow-y-auto"
        style={{
          backgroundImage:
            "linear-gradient(var(--floor-grid) 1px, transparent 1px), linear-gradient(90deg, var(--floor-grid) 1px, transparent 1px)",
          backgroundSize: "32px 32px",
        }}
      >
        <div className="mx-auto max-w-7xl p-4 sm:p-6">
          {error && <p className="mb-3 text-sm text-down">{error}</p>}
          {flow.errors.length > 0 && (
            <div className="mb-4 rounded-lg bg-down/10 px-3 py-2 text-xs text-down">
              <div className="font-semibold">{t("fileErrors")}</div>
              <ul className="mt-1 list-disc pl-4">
                {flow.errors.map((e) => (
                  <li key={`${e.field}-${e.message}`}>
                    {e.field ? `${e.field}: ${e.message}` : e.message}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="grid grid-cols-1 gap-4 min-[900px]:grid-cols-4">
            {ZONES.map((zone) => (
              <ZoneCard
                key={zone}
                zone={zone}
                members={members[zone]}
                wide={WIDE.includes(zone)}
                onOpen={setPanel}
              />
            ))}
            <section
              aria-label={t("liveMeeting")}
              className="flex flex-col gap-2 rounded-2xl border-2 border-accent/40 bg-surface/60 p-4 shadow-card backdrop-blur min-[900px]:col-span-2"
            >
              <h2 className="text-sm font-semibold">{t("liveMeeting")}</h2>
              {running ? (
                <>
                  <p className="text-xl font-semibold">{word(running.kind)}</p>
                  <p className="text-sm text-muted">
                    {t("inRoomCount", { n: inRoom.size })}
                  </p>
                </>
              ) : (
                <p className="text-sm text-muted">{t("noLiveMeeting")}</p>
              )}
              <button
                type="button"
                onClick={() => onNavigate("room")}
                className="mt-auto min-h-11 self-start rounded-lg text-sm font-semibold text-accent-strong hover:underline"
              >
                {t("enterRoom")} →
              </button>
            </section>
            <section
              aria-label={t("todayFeed")}
              className="flex flex-col gap-2 rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card min-[900px]:col-span-2"
            >
              <h2 className="text-sm font-semibold">{t("todayFeed")}</h2>
              {feed.length === 0 ? (
                <p className="text-sm text-muted">{t("noFeedToday")}</p>
              ) : (
                <ul className="space-y-1 font-mono text-xs leading-relaxed">
                  {feed.map((line) => (
                    <li key={line.key} className="truncate">
                      <span className="text-muted">
                        {clock(line.at, locale)}
                      </span>{" "}
                      <span className="text-fg">{word(line.sender)}</span>{" "}
                      <span className="text-muted">{line.text}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>
      </main>

      {panel === "add" && options && (
        <Drawer
          title={t("addRole")}
          onClose={closePanel}
          suspended={!!flow.pending}
        >
          {notice}
          <NewRoleForm
            defaultOpen
            models={options.models}
            servers={options.mcp_servers}
            skills={options.skills}
            onCreated={() => {
              closePanel();
              load();
            }}
          />
        </Drawer>
      )}
      {panel === "bulk" && options && (
        <Drawer
          title={t("bulkModel")}
          onClose={closePanel}
          suspended={!!flow.pending}
        >
          {notice}
          <BulkModel
            roles={draft}
            models={options.models}
            providers={options.model_providers}
            busy={flow.busy}
            dirty={changed}
            onApply={(next) => {
              setDraft(next);
              void flow.save((confirm) =>
                api.saveConfig("roles", { roles: next }, confirm),
              );
            }}
          />
        </Drawer>
      )}
      {panel === "attendance" && attendance && (
        <Drawer
          title={t("attendance")}
          onClose={closePanel}
          suspended={!!flow.pending}
        >
          <AttendancePanel data={attendance} onChange={setAttendance} />
        </Drawer>
      )}
      {panel === "history" && (
        <Drawer
          title={t("historyTitle")}
          onClose={closePanel}
          suspended={!!flow.pending}
        >
          <ConfigHistory
            target="roles"
            refreshKey={flow.savedAt}
            onRestore={(id) =>
              void flow.save((confirm) => api.rollback(id, confirm))
            }
          />
        </Drawer>
      )}
      {selectedRole && options && (
        <Drawer
          title={word(selectedRole.id, selectedRole.display_name)}
          onClose={closePanel}
          suspended={!!flow.pending}
        >
          {notice}
          <RoleCard
            role={selectedRole}
            models={options.models}
            servers={options.mcp_servers}
            skills={options.skills}
            onChange={(next) =>
              setDraft((current) =>
                current.map((r, i) => (i === selected ? next : r)),
              )
            }
            onDelete={
              attendance?.deletable.includes(selectedRole.id)
                ? () => {
                    void flow.save(() => api.deleteRole(selectedRole.id));
                    closePanel();
                  }
                : undefined
            }
          />
          <div className="mt-4 flex justify-end">{saveButton}</div>
        </Drawer>
      )}
      {flow.pending && (
        <LoosenDialog
          loosenings={flow.pending.loosenings}
          onConfirm={flow.confirm}
          onCancel={flow.cancel}
        />
      )}
    </div>
  );
}
