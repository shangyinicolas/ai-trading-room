import { Check, Info } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type {
  AttendanceOut,
  ConfigGroupOut,
  ConfigOptionsOut,
} from "../api/types.gen";
import { type Key, useI18n } from "../i18n";
import { Person } from "../people/Person";
import type { RoleValues } from "../roles/RoleCard";
import { type AttendanceMode, attendanceOf, pinsFor } from "./attendanceOf";
import { ConfigHistory } from "./ConfigHistory";
import { LoosenDialog } from "./LoosenDialog";
import { useSave } from "./useSave";

const MODE_LABEL: Record<AttendanceMode, Key> = {
  always: "modeAlways",
  on_call: "modeOnCall",
  background: "modeBackground",
  never: "modeNever",
};

const ROW_GRID =
  "md:grid-cols-[minmax(0,13rem)_minmax(0,1fr)_minmax(0,12rem)_minmax(0,10rem)]";

const SELECT =
  "min-h-11 w-full rounded-lg border border-line bg-surface-2 px-2.5 text-sm text-fg disabled:opacity-50";

function rolesOf(group: ConfigGroupOut): RoleValues[] {
  return (group.values.roles ?? []) as RoleValues[];
}

/** One row per role: duty, model and attendance. Models save with the roles
 * file (loosening check, history); attendance saves as each kind's pins. */
export function RolesModels({
  group,
  options,
  appliesNote,
  onSaved,
}: {
  group: ConfigGroupOut;
  options: ConfigOptionsOut;
  appliesNote: string;
  onSaved: () => void;
}) {
  const { t, word } = useI18n();
  const original = JSON.stringify(rolesOf(group));
  const [draft, setDraft] = useState<RoleValues[]>(() => rolesOf(group));
  useEffect(() => setDraft(JSON.parse(original) as RoleValues[]), [original]);
  const [attendance, setAttendance] = useState<AttendanceOut | null>(null);
  const [meetings, setMeetings] = useState<Record<string, string[]> | null>(
    null,
  );
  const [busyRole, setBusyRole] = useState<string | null>(null);
  const [savedRole, setSavedRole] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fail = useCallback(
    (e: unknown) => setError(e instanceof Error ? e.message : String(e)),
    [],
  );

  useEffect(() => {
    api.attendance().then(setAttendance, fail);
    api.roles().then((r) => setMeetings(r.meetings), fail);
  }, [fail]);

  const flow = useSave(onSaved);
  const changed = JSON.stringify(draft) !== original;
  const editable = group.editable;

  const setModel = (id: string, model: string) =>
    setDraft((current) =>
      current.map((r) => (r.id === id ? { ...r, model } : r)),
    );

  const setMode = async (id: string, on: boolean, kinds: string[]) => {
    if (!attendance) return;
    setBusyRole(id);
    setSavedRole(null);
    setError(null);
    let next = attendance;
    try {
      for (const name of kinds) {
        const kind = next.kinds.find((k) => k.kind === name);
        if (!kind) continue;
        const saved = await api.setPins(name, pinsFor(kind, id, on));
        next = {
          ...next,
          kinds: next.kinds.map((k) => (k.kind === name ? saved : k)),
        };
      }
      setSavedRole(id);
    } catch (e) {
      fail(e);
    } finally {
      setAttendance(next);
      setBusyRole(null);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <h2 className="text-xl font-semibold text-fg">
            {t("rolesModelsTitle")}
          </h2>
          <p className="text-sm text-muted">{t("rolesModelsHelp")}</p>
        </div>
        {editable && (
          <div className="flex items-center gap-3">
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
                  api.saveConfig("roles", { roles: draft }, confirm),
                )
              }
              className="min-h-11 rounded-xl bg-accent px-5 text-sm font-semibold text-accent-fg transition-colors hover:bg-accent-strong disabled:opacity-40"
            >
              {flow.busy ? t("saving") : t("save")}
            </button>
          </div>
        )}
      </div>
      {appliesNote && (
        <p className="flex items-start gap-2 rounded-xl bg-info/10 px-3 py-2 text-sm text-fg">
          <Info size={15} className="mt-0.5 shrink-0 text-info" />
          {appliesNote}
        </p>
      )}
      {error && <p className="text-sm text-down">{error}</p>}
      {flow.errors.length > 0 && (
        <div className="rounded-xl bg-down/10 px-3 py-2 text-sm text-down">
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
      <div className="rounded-2xl border border-line-soft bg-surface/80 px-4 shadow-card sm:px-5">
        <div
          aria-hidden="true"
          className={`hidden gap-4 border-b border-line-soft py-2.5 text-xs text-muted md:grid ${ROW_GRID}`}
        >
          <span>{t("rolesColRole")}</span>
          <span>{t("rolesColDuty")}</span>
          <span>{t("rolesColModel")}</span>
          <span>{t("rolesColAttendance")}</span>
        </div>
        <ul className="divide-y divide-line-soft">
          {draft.map((role) => {
            const name = word(role.id, role.display_name);
            const seat =
              attendance && meetings
                ? attendanceOf(role, attendance, meetings)
                : null;
            const models =
              role.model && !options.models.includes(role.model)
                ? [role.model, ...options.models]
                : options.models;
            return (
              <li
                key={role.id}
                data-role={role.id}
                className={`grid items-center gap-x-4 gap-y-2 py-3 ${ROW_GRID}`}
              >
                <span className="flex min-w-0 items-center gap-3">
                  <span aria-hidden="true" className="-my-1 shrink-0">
                    <Person roleId={role.id} size="sm" />
                  </span>
                  <span className="truncate text-sm font-semibold text-fg">
                    {name}
                  </span>
                </span>
                <span className="text-sm leading-relaxed text-muted">
                  {role.description ?? ""}
                </span>
                {role.kind === "code" ? (
                  <span className="font-mono text-sm text-muted">
                    {t("fixedCode")}
                  </span>
                ) : (
                  <select
                    aria-label={t("modelFor", { role: name })}
                    value={role.model ?? ""}
                    disabled={!editable}
                    onChange={(event) => setModel(role.id, event.target.value)}
                    className={`${SELECT} font-mono`}
                  >
                    {models.map((model) => (
                      <option key={model} value={model}>
                        {model}
                      </option>
                    ))}
                  </select>
                )}
                <span className="flex flex-col gap-1">
                  {seat?.editable ? (
                    <select
                      aria-label={t("attendanceFor", { role: name })}
                      value={seat.mixed ? "mixed" : seat.mode}
                      disabled={busyRole !== null}
                      onChange={(event) =>
                        void setMode(
                          role.id,
                          event.target.value === "always",
                          seat.benchKinds,
                        )
                      }
                      className={SELECT}
                    >
                      {seat.mixed && (
                        <option value="mixed" disabled>
                          {t("modeMixed")}
                        </option>
                      )}
                      <option value="always">{t("modeAlways")}</option>
                      <option value="on_call">{t("modeOnCall")}</option>
                    </select>
                  ) : seat ? (
                    <span
                      data-mode={seat.mode}
                      className={`text-sm ${seat.mode === "always" ? "font-medium text-fg" : "text-muted"}`}
                    >
                      {t(MODE_LABEL[seat.mode])}
                    </span>
                  ) : (
                    <span className="text-sm text-muted">-</span>
                  )}
                  {savedRole === role.id && (
                    <span className="flex items-center gap-1 text-xs text-up">
                      <Check size={12} />
                      {t("attendanceSaved")}
                    </span>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
      {editable && (
        <ConfigHistory
          target="roles"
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
