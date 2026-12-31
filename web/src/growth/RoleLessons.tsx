import { Trash2 } from "lucide-react";
import type { RoleLessonsOut, SymbolLessonOut } from "../api/types.gen";
import { useI18n } from "../i18n";
import { Person } from "../people/Person";

/** How much each role reads: its lessons against the limit, its prompt size. */
export function RoleLessons({
  roles,
  onDelete,
}: {
  roles: RoleLessonsOut[];
  onDelete: (lessonId: number) => void;
}) {
  const { t, word } = useI18n();
  return (
    <section
      aria-label={t("whatRolesRead")}
      className="rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card sm:p-5"
    >
      <h2 className="text-base font-semibold text-fg">{t("whatRolesRead")}</h2>
      <ul className="mt-2 divide-y divide-line-soft">
        {roles.map((role) => {
          const used = role.lessons.length;
          return (
            <li key={role.role_id}>
              <details>
                <summary className="flex min-h-11 cursor-pointer list-none items-center gap-3 py-2 [&::-webkit-details-marker]:hidden">
                  <span aria-hidden="true" className="-my-1 shrink-0">
                    <Person roleId={role.role_id} size="sm" />
                  </span>
                  <span className="min-w-0 flex-1 text-sm text-fg">
                    <span className="font-medium">
                      {word(role.role_id, role.display_name)}
                    </span>{" "}
                    <span className="num text-muted">
                      {used}/{role.limit}
                    </span>
                    <span className="block text-xs text-muted">
                      {t("promptChars", { n: role.prompt_chars })}
                    </span>
                    <span className="mt-1.5 block h-1.5 rounded-full bg-surface-3">
                      <span
                        className="block h-1.5 rounded-full bg-accent"
                        style={{
                          width: `${Math.min(100, (used / role.limit) * 100)}%`,
                        }}
                      />
                    </span>
                  </span>
                </summary>
                {used === 0 ? (
                  <p className="mb-2 pl-[54px] text-xs text-muted">
                    {t("noLessons")}
                  </p>
                ) : (
                  <ul className="mb-2 space-y-1 pl-[54px]">
                    {role.lessons.map((lesson) => (
                      <li
                        key={lesson.lesson_id}
                        className="flex items-start gap-2 text-sm leading-relaxed text-muted"
                      >
                        <span className="flex-1 py-2">{lesson.text}</span>
                        <button
                          type="button"
                          aria-label={t("deleteLesson")}
                          title={t("deleteLesson")}
                          onClick={() => onDelete(lesson.lesson_id)}
                          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-down/10 hover:text-down"
                        >
                          <Trash2 size={15} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </details>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Lessons on one stock: every role sees them when it is discussed. */
export function SymbolLessons({
  lessons,
  onDelete,
}: {
  lessons: SymbolLessonOut[];
  onDelete: (lessonId: number) => void;
}) {
  const { t } = useI18n();
  if (lessons.length === 0) return null;
  return (
    <section
      aria-label={t("stockLessons")}
      className="rounded-2xl border border-line-soft bg-surface/80 p-4 shadow-card sm:p-5"
    >
      <h2 className="text-base font-semibold text-fg">{t("stockLessons")}</h2>
      <ul className="mt-2 divide-y divide-line-soft">
        {lessons.map((lesson) => (
          <li
            key={lesson.lesson_id}
            className="flex items-start gap-2 text-sm leading-relaxed text-muted"
          >
            <span className="mt-2 rounded-md bg-accent/15 px-1.5 py-0.5 font-mono text-xs font-semibold text-accent-strong">
              {lesson.symbol}
            </span>
            <span className="flex-1 py-2">{lesson.text}</span>
            <button
              type="button"
              aria-label={t("deleteLesson")}
              title={t("deleteLesson")}
              onClick={() => onDelete(lesson.lesson_id)}
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-down/10 hover:text-down"
            >
              <Trash2 size={15} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
