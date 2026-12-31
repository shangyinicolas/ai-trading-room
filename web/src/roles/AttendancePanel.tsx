import { Check, Lock } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AttendanceOut, KindAttendanceOut } from "../api/types.gen";
import { useI18n } from "../i18n";

type Kind = KindAttendanceOut;

/** One meeting kind: the bench as pin checkboxes, then the manager's review. */
function KindSection({
  kind,
  onSaved,
}: {
  kind: Kind;
  onSaved: (k: Kind) => void;
}) {
  const { t, word, locale } = useI18n();
  const [pins, setPins] = useState<string[]>(kind.pins);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setPins(kind.pins), [kind.pins]);
  const changed =
    JSON.stringify([...pins].sort()) !== JSON.stringify([...kind.pins].sort());
  const name = (id: string) =>
    kind.bench.find((b) => b.id === id)?.display_name ?? word(id);

  const toggle = (id: string) => {
    const role = kind.bench.find((b) => b.id === id);
    const members = role?.group
      ? kind.bench
          .filter((b) => b.group && b.stage === role.stage)
          .map((b) => b.id)
      : [id];
    const on = pins.includes(id);
    setPins((current) =>
      on
        ? current.filter((p) => !members.includes(p))
        : [...new Set([...current, ...members])],
    );
    setSaved(false);
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const ordered = kind.bench
        .map((b) => b.id)
        .filter((id) => pins.includes(id));
      onSaved(await api.setPins(kind.kind, ordered));
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const review = kind.review;
  return (
    <fieldset
      aria-label={kind.kind}
      className="rounded-xl border border-line-soft bg-surface-2/40 p-4"
    >
      <legend className="px-1 text-sm font-semibold text-fg">
        {word(kind.kind)}
      </legend>
      {kind.bench.length > 0 && (
        <>
          <div className="mb-1 text-xs font-medium text-muted">
            {t("pinned")}
          </div>
          <ul className="space-y-1.5">
            {kind.bench.map((role) => (
              <li key={role.id}>
                <label className="flex items-start gap-2 text-sm text-fg">
                  <input
                    type="checkbox"
                    checked={pins.includes(role.id)}
                    onChange={() => toggle(role.id)}
                    className="mt-1 accent-[var(--color-accent)]"
                  />
                  <span>
                    {role.display_name}
                    {role.description && (
                      <span className="block text-xs text-subtle">
                        {role.description}
                      </span>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-subtle">{t("groupNote")}</p>
          <div className="mt-2 flex items-center gap-2">
            <button
              type="button"
              disabled={!changed || busy}
              onClick={() => void save()}
              className="rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-accent-fg disabled:opacity-40"
            >
              {t("savePins")}
            </button>
            {saved && !changed && (
              <span className="flex items-center gap-1 text-xs text-up">
                <Check size={12} />
                {t("pinsSaved")}
              </span>
            )}
          </div>
          {error && <p className="mt-1 text-xs text-down">{error}</p>}
        </>
      )}
      <div className="mt-4 text-xs">
        <div className="font-medium text-muted">{t("managerSuggests")}</div>
        {review ? (
          <p className="mt-1 text-fg">
            {review.next_invites.map(name).join(", ") || t("nobody")}
            <span className="text-subtle">
              {" "}
              · {review.reason} ·{" "}
              {new Date(review.created_at).toLocaleString(locale)}
            </span>
          </p>
        ) : (
          <p className="mt-1 text-subtle">{t("noReviewYet")}</p>
        )}
        {kind.history.length > 1 && (
          <details className="mt-2">
            <summary className="cursor-pointer text-muted">
              {t("recentReviews")}
            </summary>
            <ul className="mt-1 space-y-1 text-subtle">
              {kind.history.map((item) => (
                <li key={`${item.meeting_id}-${item.created_at}`}>
                  {new Date(item.created_at).toLocaleDateString(locale)}:{" "}
                  {item.next_invites.map(name).join(", ") || t("nobody")} ·{" "}
                  {item.reason}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </fieldset>
  );
}

/** Core roles, and per meeting kind the user's pins and the manager's review. */
export function AttendancePanel({
  data,
  onChange,
}: {
  data: AttendanceOut;
  onChange: (next: AttendanceOut) => void;
}) {
  const { t, word } = useI18n();
  return (
    <section
      aria-label={t("attendance")}
      className="mb-6 rounded-2xl border border-line-soft bg-surface p-5 shadow-card"
    >
      <h2 className="text-base font-semibold text-fg">{t("attendance")}</h2>
      <p className="mt-1 text-xs text-muted">{t("attendanceHelp")}</p>
      <div className="mt-3 text-xs font-medium text-muted">
        {t("coreRoles")}
      </div>
      <div className="mt-1 flex flex-wrap gap-1.5">
        {data.core.map((id) => (
          <span
            key={id}
            className="flex items-center gap-1 rounded-md bg-surface-2 px-2 py-0.5 text-xs text-fg"
          >
            <Lock size={10} className="text-subtle" />
            {word(id)}
          </span>
        ))}
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        {data.kinds.map((kind) => (
          <KindSection
            key={kind.kind}
            kind={kind}
            onSaved={(next) =>
              onChange({
                ...data,
                kinds: data.kinds.map((k) => (k.kind === next.kind ? next : k)),
              })
            }
          />
        ))}
      </div>
    </section>
  );
}
