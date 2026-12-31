import { Check, Clock, Lightbulb, X } from "lucide-react";
import { useState } from "react";
import type { ProposalOut, ReflectionOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { Person } from "../people/Person";

/** Lines only in the new prompt get "+", lines only in the old get "-". */
export function lineDiff(before: string, after: string): string[] {
  const old = before.split("\n");
  const next = after.split("\n");
  const oldSet = new Set(old);
  const nextSet = new Set(next);
  const out: string[] = [];
  for (const line of old) {
    if (!nextSet.has(line)) out.push(`- ${line}`);
  }
  for (const line of next) {
    out.push(oldSet.has(line) ? line : `+ ${line}`);
  }
  return out;
}

function ProposalRow({
  proposal,
  onDecide,
}: {
  proposal: ProposalOut;
  onDecide: (id: number, accept: boolean) => Promise<void>;
}) {
  const { t, word } = useI18n();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const role = word(proposal.role_id);
  const title =
    proposal.kind === "prompt"
      ? t("proposalPrompt", { role })
      : proposal.kind === "model"
        ? t("proposalModel", { role, model: proposal.model ?? "" })
        : proposal.kind === "add_role"
          ? t("proposalAddRole", { role: proposal.display_name ?? role })
          : proposal.kind === "lesson"
            ? t("proposalLesson", { role })
            : t("proposalRemoveRole", { role });
  const decide = async (accept: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await onDecide(proposal.proposal_id, accept);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const label: Record<string, string> = {
    accepted: t("accepted"),
    rejected: t("rejected"),
    stale: t("stale"),
    failed: t("failedProposal"),
  };
  return (
    <li className="rounded-xl border border-line-soft bg-surface-2/40 p-3.5">
      <div className="text-sm font-medium text-fg">{title}</div>
      <div className="mt-0.5 text-xs text-muted">{proposal.reason}</div>
      {proposal.kind === "lesson" && proposal.lesson_text && (
        <div className="mt-1 space-y-0.5 text-xs text-fg">
          <div>{proposal.lesson_text}</div>
          {proposal.replaced_text && (
            <div className="text-muted">
              {t("proposalLessonReplaces", { text: proposal.replaced_text })}
            </div>
          )}
        </div>
      )}
      {proposal.kind === "model" && (
        <div className="mt-1 font-mono text-xs text-muted">
          {proposal.current_model ?? "?"} → {proposal.model}
        </div>
      )}
      {proposal.kind === "add_role" && (
        <div className="mt-1 space-y-1 text-xs text-muted">
          <div className="font-mono">
            {proposal.role_id} · {proposal.model}
          </div>
          {proposal.description && <div>{proposal.description}</div>}
          {proposal.prompt_text && (
            <details open={proposal.status === "pending"}>
              <summary className="flex min-h-11 cursor-pointer items-center text-xs text-muted hover:text-fg">
                {t("showChanges")}
              </summary>
              <pre className="mt-1 max-h-64 overflow-auto rounded-lg bg-surface-2 p-3 leading-relaxed whitespace-pre-wrap">
                {proposal.prompt_text}
              </pre>
            </details>
          )}
        </div>
      )}
      {proposal.kind === "prompt" && proposal.prompt_text && (
        <details className="mt-2" open={proposal.status === "pending"}>
          <summary className="flex min-h-11 cursor-pointer items-center text-xs text-muted hover:text-fg">
            {t("showChanges")}
          </summary>
          <pre className="mt-1 max-h-64 overflow-auto rounded-lg bg-surface-2 p-3 text-xs leading-relaxed whitespace-pre-wrap">
            {lineDiff(proposal.current_prompt ?? "", proposal.prompt_text).map(
              (line, i) => (
                <div
                  // biome-ignore lint/suspicious/noArrayIndexKey: lines repeat
                  key={i}
                  className={
                    line.startsWith("+ ")
                      ? "text-up"
                      : line.startsWith("- ")
                        ? "text-down"
                        : "text-muted"
                  }
                >
                  {line}
                </div>
              ),
            )}
          </pre>
        </details>
      )}
      {proposal.status === "pending" ? (
        <div className="mt-3 flex gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => void decide(true)}
            className="flex min-h-11 flex-1 items-center justify-center gap-1.5 rounded-xl bg-accent px-4 text-sm font-semibold text-accent-fg transition-colors hover:bg-accent-strong disabled:opacity-40 sm:flex-none"
          >
            <Check size={15} />
            {t("accept")}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void decide(false)}
            className="flex min-h-11 flex-1 items-center justify-center gap-1.5 rounded-xl border border-line px-4 text-sm text-fg transition-colors hover:bg-surface-2 disabled:opacity-40 sm:flex-none"
          >
            <X size={15} />
            {t("decline")}
          </button>
        </div>
      ) : (
        <div className="mt-1 text-xs text-muted">
          {label[proposal.status] ?? proposal.status}
          {proposal.result ? ` · ${proposal.result}` : ""}
        </div>
      )}
      {error && <p className="mt-1 text-xs text-down">{error}</p>}
    </li>
  );
}

/** One reflection: the aha, the interviews, what changed, what waits. */
export function ReflectionCard({
  reflection,
  number,
  onDecide,
}: {
  reflection: ReflectionOut;
  number: number;
  onDecide: (id: number, accept: boolean) => Promise<void>;
}) {
  const { t, word, locale } = useI18n();
  const when = new Date(reflection.started_at).toLocaleString(locale);
  const header = (
    <div className="num text-xs text-muted">
      {when} · {t("reflectionNo", { n: number })}
    </div>
  );
  if (reflection.status !== "done") {
    const text =
      reflection.status === "running"
        ? t("reflecting")
        : reflection.status === "no_material"
          ? t("noMaterial")
          : `${t("reflectionFailed")}: ${reflection.error ?? ""}`;
    return (
      <article
        aria-label={text}
        className="rounded-2xl border border-line-soft bg-surface/80 p-4 text-sm text-muted shadow-card"
      >
        {header}
        <p className="mt-1 flex items-center gap-1.5">
          <Clock size={13} />
          {text}
        </p>
      </article>
    );
  }
  const pending = reflection.proposals.filter((p) => p.status === "pending");
  const decided = reflection.proposals.filter((p) => p.status !== "pending");
  const lessonLabel: Record<string, string> = {
    add: t("lessonAdd"),
    replace: t("lessonReplace"),
    remove: t("lessonRemove"),
    expire: t("lessonExpire"),
  };
  return (
    <article
      aria-label={reflection.headline ?? t("reflectionNo", { n: number })}
      className={`rounded-2xl border bg-surface/80 p-4 shadow-card sm:p-5 ${
        pending.length > 0 ? "border-warn/60" : "border-line-soft"
      }`}
    >
      {header}
      <h3 className="mt-1.5 flex items-start gap-2 text-lg font-semibold text-fg">
        <Lightbulb size={18} className="mt-0.5 shrink-0 text-warn" />
        {reflection.headline}
      </h3>
      <p className="mt-1.5 text-sm leading-relaxed text-muted">
        {reflection.summary}
      </p>
      {reflection.interviews.map((interview) => (
        <details
          key={`${interview.role_id}-${interview.meeting_id}`}
          className="mt-3 rounded-xl bg-surface-2/50 px-3 py-1.5"
        >
          <summary className="flex min-h-11 cursor-pointer items-center gap-2 text-sm font-medium text-fg">
            <span aria-hidden="true" className="-my-2">
              <Person roleId={interview.role_id} size="sm" />
            </span>
            {t("interviewLog")} · {word(interview.role_id)}
          </summary>
          <ul className="mt-1 mb-2 space-y-1.5 text-sm leading-relaxed">
            {interview.turns.map((turn, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: turns are ordered
              <li key={i}>
                <span className="font-semibold text-fg">
                  {word(turn.speaker)}:
                </span>{" "}
                <span className="text-muted">{turn.text}</span>
              </li>
            ))}
          </ul>
          {interview.error && (
            <p className="mt-1 text-xs text-fg">
              {t("interviewUnfinished")}: {interview.error}
            </p>
          )}
        </details>
      ))}
      {reflection.lesson_changes.length > 0 && (
        <div className="mt-3">
          <div className="text-sm font-medium text-up">
            ✅ {t("lessonsApplied")}
          </div>
          <ul className="mt-1 space-y-1 text-sm text-muted">
            {reflection.lesson_changes.map((change) => (
              <li key={`${change.action}-${change.lesson_id}`}>
                {lessonLabel[change.action] ?? change.action} ·{" "}
                {word(change.role_id)}: {change.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      {reflection.notes.length > 0 && (
        <details className="mt-2 text-xs text-muted">
          <summary className="flex min-h-11 cursor-pointer items-center hover:text-fg">
            {t("coachNotes")}
          </summary>
          <ul className="mt-1 list-disc pl-4">
            {reflection.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </details>
      )}
      {pending.length > 0 && (
        <div className="mt-3">
          <div className="text-sm font-medium text-fg">
            ⏳ {t("awaitingApproval")}
          </div>
          <ul className="mt-1 space-y-2">
            {pending.map((p) => (
              <ProposalRow
                key={p.proposal_id}
                proposal={p}
                onDecide={onDecide}
              />
            ))}
          </ul>
        </div>
      )}
      {decided.length > 0 && (
        <ul className="mt-3 space-y-2">
          {decided.map((p) => (
            <ProposalRow key={p.proposal_id} proposal={p} onDecide={onDecide} />
          ))}
        </ul>
      )}
    </article>
  );
}
