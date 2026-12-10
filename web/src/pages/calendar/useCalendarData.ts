import { useCallback, useEffect, useRef, useState } from "react";
import { useUnits } from "../../UnitsContext";
import { fetchReadinessRange } from "../../readiness/api";
import type { DailyReadiness, ReadinessBaselines } from "../../readiness/types";
import { fetchJson, jsonBody } from "../../ui/api";
import { withBlocked } from "./entryOps";
import { buildGrid, groupByDate } from "./grid";
import type { Activity, ComplianceById, ComplianceDay, Entry, Plan, Prefs, TrainingState, WeekStart } from "./types";

/** Everything the calendar loads, plus the blocked-day mutations. */
export function useCalendarData(currentMonth: Date) {
  const units = useUnits();
  const [prefs, setPrefs] = useState<Prefs>({ blocked_days: [], races: [] });
  const [plan, setPlan] = useState<Plan>({});
  const [activities, setActivities] = useState<Record<string, Activity[]>>({});
  const [compliance, setCompliance] = useState<ComplianceById>({});
  const [readiness, setReadiness] = useState<Record<string, DailyReadiness>>({});
  const [readinessBaselines, setReadinessBaselines] = useState<ReadinessBaselines | null>(null);
  const [readinessVersion, setReadinessVersion] = useState(0);
  const [trainingState, setTrainingState] = useState<TrainingState | null>(null);
  // The Settings page owns this preference; the Calendar remounts on every visit, so it picks up
  // a change on the next open. Fails soft to Monday. `weekStartLoaded` holds the compliance
  // fetch back so its first request already covers the right grid range.
  const [weekStart, setWeekStart] = useState<WeekStart>("monday");
  const [weekStartLoaded, setWeekStartLoaded] = useState(false);
  const [loading, setLoading] = useState(true);
  // A failed initial load: without the plan the grid would look like an empty calendar.
  const [loadError, setLoadError] = useState<string | null>(null);
  // A failed blocked-day save (the change is rolled back).
  const [prefsError, setPrefsError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  // Bumped once a write has been confirmed. The plan-derived figures below are also refetched
  // on every plan change, but an optimistic change (a drag) is shown before the server has it,
  // so that fetch can return the old numbers; this one cannot.
  const [confirmed, setConfirmed] = useState(0);
  const refreshDerived = useCallback(() => setConfirmed(n => n + 1), []);

  useEffect(() => {
    fetchJson<{ week_start?: string }>("/api/settings")
      .then(s => { if (s.week_start === "sunday") setWeekStart("sunday"); })
      .catch(() => {})
      .finally(() => setWeekStartLoaded(true));
  }, []);

  // Load, projected ramp and plan conflicts depend on the plan and blocked days/races, so they
  // are refetched whenever either changes (the backend is the single source of these numbers).
  // Secondary: the grid is complete without it, so a failure only hides the load strip.
  useEffect(() => {
    let cancelled = false;
    fetchJson<TrainingState>("/api/calendar/training-state")
      .then(state => { if (!cancelled) setTrainingState(state); })
      .catch(() => { if (!cancelled) setTrainingState(null); });
    return () => { cancelled = true; };
  }, [plan, prefs, units.system, confirmed]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    Promise.all([
      fetchJson<Prefs>("/api/calendar/prefs"),
      fetchJson<Entry[]>("/api/calendar/entries"),
      fetchJson<Activity[]>("/api/activities"),
    ])
      .then(([loadedPrefs, planRows, activityRows]) => {
        if (cancelled) return;
        setPrefs(loadedPrefs);
        setPlan(groupByDate(planRows));
        const byDate: Record<string, Activity[]> = {};
        for (const a of activityRows) (byDate[a.date] ??= []).push(a);
        setActivities(byDate);
      })
      .catch((e: Error) => {
        if (!cancelled) setLoadError(`Couldn't load the calendar: ${e.message}`);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [attempt]);

  // Compliance (plan-vs-actual) is fetched per-visible-grid-range rather than once for all
  // time, matching how the grid itself is paginated by month. Refetched when the plan changes,
  // since an edit changes what each day is scored against.
  useEffect(() => {
    if (!weekStartLoaded) return;
    let cancelled = false;
    const cells = buildGrid(currentMonth, weekStart);
    const start = cells[0].dateStr;
    const end = cells[cells.length - 1].dateStr;
    fetchJson<{ days: ComplianceDay[] }>(
      `/api/calendar/compliance?start_date=${start}&end_date=${end}`,
    )
      .then(res => {
        if (cancelled) return;
        const byEntry: ComplianceById = {};
        for (const d of res.days) if (d.entry_id != null) byEntry[d.entry_id] = d;
        setCompliance(byEntry);
      })
      .catch(() => {
        // Secondary: the plan still renders; only the status dots are missing.
        if (!cancelled) setCompliance({});
      });
    return () => { cancelled = true; };
    // units.system: compliance notes are rendered server-side in the current units.
  }, [currentMonth, units.system, plan, confirmed, weekStart, weekStartLoaded]);

  // Daily readiness check-ins for the visible month grid (secondary: fails soft to empty).
  useEffect(() => {
    if (!weekStartLoaded) return;
    let cancelled = false;
    const cells = buildGrid(currentMonth, weekStart);
    const start = cells[0].dateStr;
    const end = cells[cells.length - 1].dateStr;
    fetchReadinessRange(start, end)
      .then(res => {
        if (cancelled) return;
        const byDate: Record<string, DailyReadiness> = {};
        for (const e of res.entries) byDate[e.date] = e;
        setReadiness(byDate);
        setReadinessBaselines(res.baselines);
      })
      .catch(() => {
        if (!cancelled) setReadiness({});
      });
    return () => { cancelled = true; };
  }, [currentMonth, weekStart, weekStartLoaded, readinessVersion, attempt]);

  const reloadReadiness = useCallback(() => setReadinessVersion(n => n + 1), []);

  const setReadinessDay = useCallback(
    (day: string, entry: DailyReadiness | null, baselines?: ReadinessBaselines) => {
      setReadiness(prev => {
        const next = { ...prev };
        if (entry) next[day] = entry;
        else delete next[day];
        return next;
      });
      if (baselines) setReadinessBaselines(baselines);
    },
    [],
  );

  const setActivityRpe = useCallback((activityId: number, rpe: number | null) => {
    setActivities(prev => {
      let changed = false;
      const next: Record<string, Activity[]> = {};
      for (const [day, list] of Object.entries(prev)) {
        if (list.some(a => a.id === activityId)) {
          changed = true;
          next[day] = list.map(a => (a.id === activityId ? { ...a, perceived_exertion: rpe } : a));
        } else {
          next[day] = list;
        }
      }
      return changed ? next : prev;
    });
  }, []);

  // Re-read the entries after a write the server may have adjusted (a structure sets the
  // duration, a race link changes the day). Cheaper to reason about than patching local copies.
  const reloadPlan = useCallback(() => {
    return fetchJson<Entry[]>("/api/calendar/entries")
      .then(rows => { setPlan(groupByDate(rows)); refreshDerived(); })
      .catch(() => {});
  }, [refreshDerived]);

  // Optimistic: show the change at once. If the save fails, show what the server actually has
  // (several quick changes can overlap, so "the previous value" is not reliably the saved one).
  const savePrefs = useCallback((updated: Prefs) => {
    setPrefs(updated);
    setPrefsError(null);
    fetchJson("/api/calendar/prefs", jsonBody("PUT", updated))
      .then(refreshDerived)
      .catch(() => {
        setPrefsError("Couldn't save your last change to blocked days. Try again.");
        fetchJson<Prefs>("/api/calendar/prefs").then(setPrefs).catch(() => {});
      });
  }, [refreshDerived]);

  // Read through a ref: a travel block saves its entries first, so by the time it blocks the days
  // the `prefs` its click handler closed over may be out of date.
  const latestPrefs = useRef(prefs);
  latestPrefs.current = prefs;
  const setBlocked = useCallback((dates: string[], blocked: boolean) => {
    const current = latestPrefs.current;
    const updated = { ...current, blocked_days: withBlocked(current.blocked_days, dates, blocked) };
    latestPrefs.current = updated;
    savePrefs(updated);
  }, [savePrefs]);

  const toggleBlocked = (date: string) => setBlocked([date], !prefs.blocked_days.includes(date));

  return {
    prefs, plan, setPlan, reloadPlan, activities, setActivityRpe, compliance, readiness, readinessBaselines, reloadReadiness, setReadinessDay,
    trainingState, toggleBlocked, setBlocked, weekStart,
    loading, loadError, prefsError, reload: () => setAttempt(n => n + 1), confirmed, refreshDerived,
  };
}
