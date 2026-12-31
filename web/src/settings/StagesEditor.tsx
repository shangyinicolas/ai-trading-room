import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { useI18n } from "../i18n";

export interface Stage {
  kind: string;
  roles: string[];
}

interface Props {
  stages: Stage[];
  kinds: string[];
  roleIds: string[];
  onChange: (stages: Stage[]) => void;
}

/** A meeting's stages in order, each with the roles that take part. */
export function StagesEditor({ stages, kinds, roleIds, onChange }: Props) {
  const { t, word } = useI18n();
  const replace = (index: number, stage: Stage) =>
    onChange(stages.map((s, i) => (i === index ? stage : s)));
  const move = (index: number, by: number) => {
    const next = [...stages];
    const [item] = next.splice(index, 1);
    if (item === undefined) return;
    next.splice(index + by, 0, item);
    onChange(next);
  };
  const iconButton =
    "flex h-11 w-11 items-center justify-center rounded-lg text-muted hover:bg-surface-3 hover:text-fg disabled:opacity-30";
  return (
    <div className="py-3">
      <ol className="space-y-2">
        {stages.map((stage, index) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: stages have no id; their order is their identity
            key={index}
            data-testid="stage"
            className="rounded-xl border border-line-soft bg-surface-2/50 p-3"
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="num w-6 text-xs text-muted">{index + 1}</span>
              <select
                aria-label={t("stageKind")}
                value={stage.kind}
                onChange={(event) =>
                  replace(index, { ...stage, kind: event.target.value })
                }
                className="min-h-11 rounded-lg border border-line bg-surface px-2 text-sm text-fg"
              >
                {kinds.map((kind) => (
                  <option key={kind} value={kind}>
                    {word(kind)}
                  </option>
                ))}
              </select>
              <span className="flex-1" />
              <button
                type="button"
                aria-label={t("moveUp")}
                title={t("moveUp")}
                disabled={index === 0}
                onClick={() => move(index, -1)}
                className={iconButton}
              >
                <ArrowUp size={14} />
              </button>
              <button
                type="button"
                aria-label={t("moveDown")}
                title={t("moveDown")}
                disabled={index === stages.length - 1}
                onClick={() => move(index, 1)}
                className={iconButton}
              >
                <ArrowDown size={14} />
              </button>
              <button
                type="button"
                aria-label={t("removeStage")}
                title={t("removeStage")}
                onClick={() => onChange(stages.filter((_, i) => i !== index))}
                className="flex h-11 w-11 items-center justify-center rounded-lg text-muted hover:bg-down/10 hover:text-down"
              >
                <Trash2 size={14} />
              </button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1 pl-8">
              {roleIds.map((id) => {
                const on = stage.roles.includes(id);
                return (
                  <button
                    key={id}
                    type="button"
                    aria-pressed={on}
                    onClick={() =>
                      replace(index, {
                        ...stage,
                        roles: on
                          ? stage.roles.filter((r) => r !== id)
                          : [...stage.roles, id],
                      })
                    }
                    className={`min-h-11 rounded-lg border px-2.5 text-xs transition-colors ${
                      on
                        ? "border-accent/50 bg-accent/15 text-accent"
                        : "border-line-soft text-muted hover:text-fg"
                    }`}
                  >
                    {word(id)}
                  </button>
                );
              })}
            </div>
          </li>
        ))}
      </ol>
      <button
        type="button"
        onClick={() =>
          onChange([...stages, { kind: kinds[0] ?? "", roles: [] }])
        }
        className="mt-2 flex min-h-11 items-center gap-1 rounded-lg border border-dashed border-line px-3 text-sm text-muted hover:text-fg"
      >
        <Plus size={12} />
        {t("addStage")}
      </button>
    </div>
  );
}
