import {
  Check,
  Info,
  KeyRound,
  Lock,
  Search,
  SlidersHorizontal,
  Timer,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type {
  ConfigGroupOut,
  ConfigOptionsOut,
  ConfigOverviewOut,
} from "../api/types.gen";
import { type Key, useI18n } from "../i18n";
import { ConfigHistory } from "./ConfigHistory";
import { FrequencyOverview } from "./FrequencyOverview";
import type { JsonSchema } from "./fields";
import { LoosenDialog } from "./LoosenDialog";
import { RolesModels } from "./RolesModels";
import { ObjectFields } from "./SchemaFields";
import { indexSettings, searchSettings } from "./search";
import { useSave } from "./useSave";

type Values = Record<string, unknown>;

const APPLIES_TEXT: Record<string, Key[]> = {
  immediate: ["appliesImmediate"],
  next_meeting: ["appliesNextMeeting"],
  next_tick: ["appliesNextTick"],
  restart_backend: ["appliesRestartBackend"],
  restart_broker: ["appliesRestartBroker", "appliesRestartBrokerDocker"],
  restart_guard: ["appliesRestartGuard", "appliesRestartGuardDocker"],
};

function appliesNote(applies: string[], t: (key: Key) => string): string {
  return applies
    .map((a) => (APPLIES_TEXT[a] ?? []).map((k) => t(k)).join(" "))
    .join("; ");
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function GroupPanel({
  group,
  options,
  highlight,
  onSaved,
}: {
  group: ConfigGroupOut;
  options: ConfigOptionsOut;
  highlight: string[];
  onSaved: () => void;
}) {
  const { t, word } = useI18n();
  const [draft, setDraft] = useState<Values>(() => clone(group.values));
  const original = JSON.stringify(group.values);
  useEffect(() => setDraft(JSON.parse(original) as Values), [original]);
  const changed = JSON.stringify(draft) !== original;
  const flow = useSave(onSaved);
  const root = group.json_schema as JsonSchema;
  const editable = group.editable;
  const set = (path: string[], value: unknown) =>
    setDraft((current) => {
      const next = clone(current);
      let node: Values = next;
      for (const key of path.slice(0, -1)) {
        const child = node[key];
        if (child === null || typeof child !== "object") node[key] = {};
        node = node[key] as Values;
      }
      const leaf = path[path.length - 1];
      if (leaf !== undefined) node[leaf] = value;
      return next;
    });
  useEffect(() => {
    if (highlight.length === 0) return;
    const hit = document.querySelector(
      `[data-field-path="${group.name}.${highlight[0]}"]`,
    );
    hit?.scrollIntoView?.({ block: "center" });
  }, [highlight, group.name]);

  const body = (
    <ObjectFields
      ctx={{
        group: group.name,
        root,
        errors: flow.errors,
        options,
        locked: group.locked,
        applies: group.applies,
        keyApplies: group.key_applies,
        highlight,
        onChange: editable ? set : undefined,
      }}
      schema={root}
      values={draft}
      schemaPrefix=""
      realPrefix=""
    />
  );

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h2 className="text-xl font-semibold text-fg">{word(group.name)}</h2>
        {!editable && (
          <span className="flex items-center gap-1 rounded-md bg-surface-2 px-2 py-0.5 text-xs text-muted">
            <Lock size={11} />
            {t("readOnly")}
          </span>
        )}
        <span className="flex-1" />
        {editable && (
          <>
            {flow.savedAt !== null && !changed && (
              <span className="flex items-center gap-1 text-sm text-up">
                <Check size={14} />
                {t("savedOk")}
              </span>
            )}
            <button
              type="button"
              disabled={!changed || flow.busy}
              onClick={() =>
                void flow.save((confirm) =>
                  api.saveConfig(group.name, draft, confirm),
                )
              }
              className="min-h-11 rounded-xl bg-accent px-5 text-sm font-semibold text-accent-fg transition-colors hover:bg-accent-strong disabled:opacity-40"
            >
              {flow.busy ? t("saving") : t("save")}
            </button>
          </>
        )}
      </div>
      {group.applies.length > 0 && (
        <p className="mb-3 flex items-start gap-2 rounded-xl bg-info/10 px-3 py-2 text-sm text-fg">
          <Info size={15} className="mt-0.5 shrink-0 text-info" />
          {appliesNote(group.applies, t)}
        </p>
      )}
      {!group.configured && (
        <p className="mb-3 rounded-xl border border-warn/30 bg-warn/10 px-3 py-2 text-sm text-fg">
          {t("notConfigured")}
        </p>
      )}
      {flow.errors.length > 0 && (
        <div className="mb-3 rounded-xl bg-down/10 px-3 py-2 text-sm text-down">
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
      <div className="rounded-2xl border border-line-soft bg-surface/80 px-4 py-2 shadow-card sm:px-6">
        {body}
      </div>
      {editable && (
        <ConfigHistory
          target={group.name}
          refreshKey={flow.savedAt}
          onRestore={(id) =>
            void flow.save((confirm) => api.rollback(id, confirm))
          }
        />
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

const SECRETS = "secrets";
const FREQUENCY_VIEW = "frequency";
const ROLES_VIEW = "roles-models";

const NAV_BUTTON =
  "flex min-h-11 w-full items-center gap-2 rounded-xl px-3 text-left text-sm transition-colors";
const NAV_ON = "bg-accent/15 font-semibold text-accent-strong";
const NAV_OFF = "text-muted hover:bg-surface-2 hover:text-fg";

export function SettingsPage() {
  const { t, word } = useI18n();
  const [overview, setOverview] = useState<ConfigOverviewOut | null>(null);
  const [selected, setSelected] = useState(FREQUENCY_VIEW);
  const [query, setQuery] = useState("");
  const [highlight, setHighlight] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api
      .config()
      .then(setOverview, (e: unknown) =>
        setError(e instanceof Error ? e.message : String(e)),
      );
  }, []);
  useEffect(load, [load]);
  const groups = useMemo(
    () => overview?.groups.filter((g) => g.name !== "roles") ?? [],
    [overview],
  );
  const group = groups.find((g) => g.name === selected);
  const rolesGroup = overview?.groups.find((g) => g.name === "roles");
  const index = useMemo(() => indexSettings(groups), [groups]);
  const hits = useMemo(() => searchSettings(index, query), [index, query]);
  const open = (name: string, path?: string) => {
    setSelected(name);
    setHighlight(path === undefined ? [] : [path]);
    setQuery("");
  };

  const navClass = (on: boolean) => `${NAV_BUTTON} ${on ? NAV_ON : NAV_OFF}`;
  const browsing = query.trim() === "";

  return (
    <div className="min-h-0 flex-1 overflow-y-auto bg-bg text-fg md:overflow-hidden">
      <div className="mx-auto flex max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6 md:h-full md:flex-row">
        <div className="flex shrink-0 flex-col gap-3 md:w-60 md:overflow-y-auto">
          <h1 className="flex items-center gap-2 text-2xl font-semibold">
            <SlidersHorizontal size={22} className="text-accent" />
            {t("settingsPage")}
          </h1>
          <div className="relative">
            <Search
              size={15}
              className="pointer-events-none absolute top-3.5 left-3 text-muted"
            />
            <input
              type="search"
              aria-label={t("searchPlaceholder")}
              placeholder={t("searchPlaceholder")}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              className="min-h-11 w-full rounded-xl border border-line bg-surface py-2 pr-3 pl-9 text-sm text-fg placeholder:text-muted"
            />
          </div>
          <nav aria-label={t("settingsPage")}>
            <ul className="flex flex-col gap-0.5">
              <li>
                <button
                  type="button"
                  onClick={() => open(FREQUENCY_VIEW)}
                  className={navClass(selected === FREQUENCY_VIEW && browsing)}
                >
                  <Timer size={15} />
                  {t("frequencyTitle")}
                </button>
              </li>
              {rolesGroup && (
                <li>
                  <button
                    type="button"
                    onClick={() => open(ROLES_VIEW)}
                    className={navClass(selected === ROLES_VIEW && browsing)}
                  >
                    <Users size={15} />
                    {t("rolesModelsTitle")}
                  </button>
                </li>
              )}
              {groups.map((g) => (
                <li key={g.name}>
                  <button
                    type="button"
                    onClick={() => open(g.name)}
                    className={navClass(selected === g.name && browsing)}
                  >
                    <span className="flex-1">{word(g.name)}</span>
                    {!g.editable && <Lock size={13} className="text-muted" />}
                    {!g.configured && (
                      <span className="h-2 w-2 rounded-full bg-warn" />
                    )}
                  </button>
                </li>
              ))}
              <li className="mt-2 border-t border-line-soft pt-2">
                <button
                  type="button"
                  onClick={() => open(SECRETS)}
                  className={navClass(selected === SECRETS && browsing)}
                >
                  <KeyRound size={15} />
                  {t("secretsTitle")}
                </button>
              </li>
            </ul>
          </nav>
        </div>
        <main className="min-w-0 flex-1 md:overflow-y-auto">
          <div className="mx-auto max-w-5xl pb-6">
            {error && <p className="text-sm text-down">{error}</p>}
            {overview && query.trim() !== "" && (
              <div data-testid="search-results">
                {hits.length === 0 && (
                  <p className="text-sm text-muted">{t("searchNone")}</p>
                )}
                <ul className="divide-y divide-line-soft rounded-2xl border border-line-soft bg-surface/80 px-4 shadow-card">
                  {hits.map((hit) => (
                    <li
                      key={`${hit.group}.${hit.path}`}
                      className="flex items-center gap-3 py-2.5"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="text-sm text-fg">{hit.label}</div>
                        <div className="font-mono text-xs text-muted">
                          {hit.group}.{hit.path}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => open(hit.group, hit.path)}
                        className="min-h-11 rounded-xl border border-line px-4 text-sm text-fg hover:bg-surface-2"
                      >
                        {t("openSetting")}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {overview && query.trim() === "" && selected === FREQUENCY_VIEW && (
              <FrequencyOverview groups={groups} onSaved={load} />
            )}
            {overview && query.trim() === "" && selected === SECRETS && (
              <div>
                <h2 className="mb-1 text-xl font-semibold">
                  {t("secretsTitle")}
                </h2>
                <p className="mb-4 text-sm text-muted">{t("secretsHelp")}</p>
                <ul className="divide-y divide-line-soft rounded-2xl border border-line-soft bg-surface/80 px-4 shadow-card sm:px-6">
                  {overview.secrets.map((s) => (
                    <li
                      key={s.name}
                      className="flex min-h-11 items-center justify-between py-2.5 text-sm"
                    >
                      <span className="font-mono text-xs">{s.name}</span>
                      <span className={s.is_set ? "text-up" : "text-muted"}>
                        {s.is_set ? t("isSet") : t("notSet")}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {overview && browsing && selected === ROLES_VIEW && rolesGroup && (
              <RolesModels
                group={rolesGroup}
                options={overview.options}
                appliesNote={appliesNote(rolesGroup.applies, t)}
                onSaved={load}
              />
            )}
            {overview && query.trim() === "" && group && (
              <GroupPanel
                key={group.name}
                group={group}
                highlight={highlight}
                options={overview.options}
                onSaved={load}
              />
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
