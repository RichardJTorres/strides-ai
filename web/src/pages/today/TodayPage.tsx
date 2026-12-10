import { useCallback, useEffect, useMemo, useState } from "react";
import { useProgress } from "../../progress/api";
import { fetchJson } from "../../ui/api";
import Button from "../../ui/Button";
import { formatDate } from "../../ui/format";
import { ErrorState, LoadingState, Notice } from "../../ui/states";
import { useTheme, type Mode } from "../../ui/theme";
import { dateToStr } from "../calendar/grid";
import type { Activity, ComplianceDay, Entry, TrainingState } from "../calendar/types";
import { formatSyncFreshness } from "../syncFreshness";
import PromptStartersCard from "./PromptStartersCard";
import RecentActivityCard, { type DashboardActivity } from "./RecentActivityCard";
import StatusStrip from "./StatusStrip";
import TodaySessionCard from "./TodaySessionCard";
import {
  addDays,
  buildPromptStarters,
  findNextPlannedSession,
  formatGreeting,
  selectNextRace,
} from "./prompts";

interface Props {
  mode: Mode;
  lastSyncAt: string | null;
  onSynced: () => void;
}

export default function TodayPage({ mode, lastSyncAt, onSynced }: Props) {
  const theme = useTheme();
  const isLifting = mode === "lifting";

  const todayStr = useMemo(() => dateToStr(new Date()), []);
  const weekAheadStr = useMemo(() => addDays(todayStr, 7), [todayStr]);
  const greeting = useMemo(() => formatGreeting(new Date().getHours()), []);

  const [refreshKey, setRefreshKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [activities, setActivities] = useState<DashboardActivity[]>([]);
  const [trainingState, setTrainingState] = useState<TrainingState | null>(null);
  const [upcomingEntries, setUpcomingEntries] = useState<Entry[]>([]);
  const [complianceDays, setComplianceDays] = useState<ComplianceDay[]>([]);

  const [syncing, setSyncing] = useState(false);
  const [syncNotice, setSyncNotice] = useState<{ tone: "info" | "success" | "error"; text: string } | null>(null);

  const progressState = useProgress(refreshKey);

  const loadDashboard = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      if (isLifting) {
        const acts = await fetchJson<DashboardActivity[]>(`/api/activities?mode=${mode}`, { signal });
        if (signal?.aborted) return;
        setActivities(acts);
        setTrainingState(null);
        setUpcomingEntries([]);
        setComplianceDays([]);
        setHasLoaded(true);
      } else {
        const [acts, state, entries, comp] = await Promise.all([
          fetchJson<DashboardActivity[]>(`/api/activities?mode=${mode}`, { signal }),
          fetchJson<TrainingState>(`/api/calendar/training-state?mode=${mode}`, { signal }),
          fetchJson<Entry[]>(`/api/calendar/entries?start_date=${todayStr}&end_date=${weekAheadStr}`, { signal }),
          fetchJson<{ days: ComplianceDay[] }>(
            `/api/calendar/compliance?start_date=${todayStr}&end_date=${todayStr}`,
            { signal },
          ),
        ]);
        if (signal?.aborted) return;
        setActivities(acts);
        setTrainingState(state);
        setUpcomingEntries(entries);
        setComplianceDays(comp.days ?? []);
        setHasLoaded(true);
      }
    } catch (e) {
      if (signal?.aborted) return;
      setLoadError(e instanceof Error ? e.message : "Failed to load dashboard.");
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [isLifting, mode, todayStr, weekAheadStr]);

  useEffect(() => {
    const controller = new AbortController();
    loadDashboard(controller.signal);
    return () => controller.abort();
  }, [loadDashboard, refreshKey]);

  async function handleSync() {
    setSyncing(true);
    setSyncNotice(null);
    try {
      const data = await fetchJson<{ total?: number }>("/api/sync", { method: "POST" });
      const count = data.total ?? 0;
      setSyncNotice({
        tone: count > 0 ? "success" : "info",
        text: count > 0 ? `${count} new item${count === 1 ? "" : "s"} synced.` : "Already up to date.",
      });
      setRefreshKey((k) => k + 1);
      onSynced();
    } catch (e) {
      setSyncNotice({
        tone: "error",
        text: e instanceof Error ? `Sync failed: ${e.message}` : "Sync failed.",
      });
    } finally {
      setSyncing(false);
    }
  }

  function handleActivityUpdated(patch: Partial<DashboardActivity> & { id: number }) {
    setActivities((prev) => prev.map((a) => (a.id === patch.id ? { ...a, ...patch } : a)));
  }

  const recentActivity = activities[0] ?? null;

  const todayEntries = useMemo(
    () => upcomingEntries.filter((e) => e.date === todayStr),
    [upcomingEntries, todayStr],
  );
  const nextPlanned = useMemo(
    () => findNextPlannedSession(upcomingEntries, todayStr),
    [upcomingEntries, todayStr],
  );

  const complianceByEntry = useMemo(() => {
    const map: Record<number, ComplianceDay> = {};
    for (const d of complianceDays) {
      if (d.entry_id != null) map[d.entry_id] = d;
    }
    return map;
  }, [complianceDays]);

  const matchedActivities = useMemo(() => {
    const byId = new Map<number, DashboardActivity>(activities.map((a) => [a.id, a]));
    const out: Record<number, Activity> = {};
    for (const d of complianceDays) {
      if (d.entry_id != null && d.matched_activity_id != null) {
        const hit = byId.get(d.matched_activity_id);
        if (hit) {
          out[d.entry_id] = {
            id: hit.id,
            name: hit.name ?? "Untitled",
            date: hit.date ?? todayStr,
            distance_m: hit.distance_m ?? 0,
            moving_time_s: hit.moving_time_s ?? 0,
            elevation_gain_m: hit.elevation_gain_m,
            avg_pace_s_per_km: hit.avg_pace_s_per_km,
            avg_hr: hit.avg_hr,
            sport_type: hit.sport_type ?? "",
            deep_dive_report: hit.deep_dive_report,
          };
        }
      }
    }
    return out;
  }, [activities, complianceDays, todayStr]);

  const nextRace = useMemo(
    () => selectNextRace(trainingState?.constraints?.races, todayStr),
    [trainingState, todayStr],
  );

  const isBlockedToday = useMemo(
    () => Boolean(trainingState?.constraints?.blocked_days?.includes(todayStr)),
    [trainingState, todayStr],
  );

  const promptStarters = useMemo(
    () =>
      buildPromptStarters({
        mode,
        todayStr,
        todayEntries,
        todayCompliance: complianceByEntry,
        isBlockedToday,
        recentActivity,
        nextRace,
        conflicts: trainingState?.conflicts ?? [],
        streakWeekStatus: progressState.data?.streak.this_week.status ?? null,
      }),
    [
      mode,
      todayStr,
      todayEntries,
      complianceByEntry,
      isBlockedToday,
      recentActivity,
      nextRace,
      trainingState,
      progressState.data,
    ],
  );

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 py-5 sm:py-6 space-y-5">
        {/* Header Bar */}
        <header className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <div className="flex items-center gap-2.5 flex-wrap">
              <h2 className="text-xl font-semibold text-gray-100">{greeting}</h2>
              <span
                className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${theme.accentBg} ${theme.accentBorder} ${theme.accentClass}`}
              >
                {theme.name}
              </span>
            </div>
            <p className="mt-0.5 text-sm text-gray-500">{formatDate(todayStr, "weekday")}</p>
          </div>

          <div className="flex items-center gap-3 self-start sm:self-auto">
            <span className="text-xs text-gray-500">{formatSyncFreshness(lastSyncAt)}</span>
            <Button variant="secondary" size="sm" loading={syncing} onClick={handleSync}>
              {syncing ? "Syncing…" : "Sync now"}
            </Button>
          </div>
        </header>

        {syncNotice && <Notice tone={syncNotice.tone}>{syncNotice.text}</Notice>}
        {loadError && hasLoaded && (
          <Notice tone="error">Couldn&apos;t refresh dashboard: {loadError}</Notice>
        )}

        {loading && !hasLoaded ? (
          <LoadingState label="Loading your day…" />
        ) : loadError && !hasLoaded ? (
          <ErrorState message={loadError} onRetry={() => setRefreshKey((k) => k + 1)} />
        ) : (
          <div className="space-y-5">
            {/* Status Strip */}
            <StatusStrip
              mode={mode}
              trainingState={trainingState}
              nextRace={nextRace}
              progress={progressState.data}
              activityCount={activities.length}
            />

            {/* Primary Content: Planned Session + Most Recent Activity */}
            {isLifting ? (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-stretch">
                <RecentActivityCard
                  mode={mode}
                  activity={recentActivity}
                  onActivityUpdated={handleActivityUpdated}
                />
                <PromptStartersCard starters={promptStarters} />
              </div>
            ) : (
              <>
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-stretch">
                  <TodaySessionCard
                    todayStr={todayStr}
                    todayEntries={todayEntries}
                    nextPlanned={nextPlanned}
                    complianceByEntry={complianceByEntry}
                    matchedActivities={matchedActivities}
                    isBlockedToday={isBlockedToday}
                    onUpdated={() => setRefreshKey((k) => k + 1)}
                  />
                  <RecentActivityCard
                    mode={mode}
                    activity={recentActivity}
                    onActivityUpdated={handleActivityUpdated}
                  />
                </div>
                <PromptStartersCard starters={promptStarters} />
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
