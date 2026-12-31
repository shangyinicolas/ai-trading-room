import { Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type {
  ReflectionsOut,
  StrategiesOut,
  TrackRecordOut,
} from "../api/types.gen";
import { useI18n } from "../i18n";
import { CostBreakdown } from "./CostBreakdown";
import { ReflectionCard } from "./ReflectionCard";
import { RoleLessons, SymbolLessons } from "./RoleLessons";
import { StrategyLibrarySection } from "./StrategyLibrary";
import { TrackRecordSection } from "./TrackRecord";

const POLL_MS = 3000;

/** The coach's growth diary: one card per reflection, newest first. */
export function GrowthPage() {
  const { t } = useI18n();
  const [data, setData] = useState<ReflectionsOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [track, setTrack] = useState<TrackRecordOut | null>(null);
  const [trackError, setTrackError] = useState<string | null>(null);
  const [lab, setLab] = useState<StrategiesOut | null>(null);
  const [labError, setLabError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await api.reflections());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    api
      .trackRecord()
      .then(setTrack, (e: unknown) =>
        setTrackError(e instanceof Error ? e.message : String(e)),
      );
    api
      .strategies()
      .then(setLab, (e: unknown) =>
        setLabError(e instanceof Error ? e.message : String(e)),
      );
  }, []);

  const running = data?.running ?? false;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [running, load]);

  const start = async () => {
    setStarting(true);
    setError(null);
    try {
      await api.startReflection();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setStarting(false);
    }
  };

  const decide = async (id: number, accept: boolean) => {
    try {
      if (accept) await api.acceptProposal(id);
      else await api.rejectProposal(id);
    } finally {
      await load();
    }
  };

  const deleteLesson = (id: number) => {
    void api
      .deleteLesson(id)
      .then(load, (e: unknown) =>
        setError(e instanceof Error ? e.message : String(e)),
      );
  };

  const reflections = data?.reflections ?? [];
  const total = reflections.length;
  const busy = running || starting;
  return (
    <main className="min-h-0 flex-1 overflow-y-auto bg-bg text-fg">
      <div className="mx-auto flex max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6">
        <header className="flex flex-wrap items-end gap-4">
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <h1 className="flex items-center gap-2 text-2xl font-semibold">
              <Sparkles size={22} className="text-accent" />
              {t("growth")}
            </h1>
            <p className="max-w-3xl text-sm text-muted">{t("growthHelp")}</p>
          </div>
          <button
            type="button"
            disabled={busy || data?.available === false}
            onClick={() => void start()}
            className="min-h-11 rounded-xl bg-accent px-5 text-sm font-semibold text-accent-fg shadow-card transition-colors hover:bg-accent-strong disabled:opacity-40"
          >
            {busy ? t("reflecting") : t("reflectNow")}
          </button>
        </header>
        {data?.available === false && data.reason && (
          <p className="rounded-xl border border-warn/30 bg-warn/10 px-4 py-2.5 text-sm text-fg">
            {data.reason}
          </p>
        )}
        {error && <p className="text-sm text-down">{error}</p>}
        {trackError && (
          <p className="text-sm text-down">
            {t("trackRecord")}: {trackError}
          </p>
        )}
        {track && (
          <TrackRecordSection
            record={track.record}
            names={Object.fromEntries(
              (data?.roles ?? []).map((r) => [r.role_id, r.display_name]),
            )}
          />
        )}
        {labError && (
          <p className="text-sm text-down">
            {t("strategyLibrary")}: {labError}
          </p>
        )}
        {lab && <StrategyLibrarySection snapshot={lab.snapshot} />}
        <CostBreakdown />
        <div className="grid gap-5 lg:grid-cols-3">
          <section
            aria-labelledby="coach-reflections"
            className="flex flex-col gap-4 lg:col-span-2"
          >
            <h2
              id="coach-reflections"
              className="text-base font-semibold text-fg"
            >
              {t("coachReflection")}
            </h2>
            {data && total === 0 && (
              <p className="rounded-2xl border border-dashed border-line px-4 py-6 text-center text-sm text-muted">
                {t("noReflections")}
              </p>
            )}
            {reflections.map((reflection) => (
              <ReflectionCard
                key={reflection.reflection_id}
                reflection={reflection}
                number={reflection.reflection_id}
                onDecide={decide}
              />
            ))}
          </section>
          {data && (
            <div className="flex flex-col gap-4">
              <RoleLessons roles={data.roles} onDelete={deleteLesson} />
              <SymbolLessons
                lessons={data.symbol_lessons}
                onDelete={deleteLesson}
              />
            </div>
          )}
        </div>
      </div>
    </main>
  );
}
