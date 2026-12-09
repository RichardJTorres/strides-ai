import { useEffect, useState } from "react";
import { hrefFor, navigate } from "../../nav";
import { useUnits } from "../../UnitsContext";
import Badge from "../../ui/Badge";
import Button from "../../ui/Button";
import { fetchJson } from "../../ui/api";
import { formatDate, formatDuration } from "../../ui/format";
import { Notice } from "../../ui/states";
import { useTheme } from "../../ui/theme";
import { handOffActivity, PENDING_CHAT_DRAFT_KEY } from "../chatActivityHandoff";
import {
  COMPLIANCE_STATUS_LABELS,
  FALLBACK_WORKOUT_COLOR,
  ROUTE_CAPABLE_WORKOUT_TYPES,
  VERDICT_STYLES,
  WORKOUT_COLORS,
} from "../calendar/constants";
import { formatGoalTime } from "../calendar/entryOps";
import type { Activity, ComplianceDay, Entry, NutritionData, RouteAnalysis } from "../calendar/types";

const COMPLIANCE_TONE: Record<ComplianceDay["status"], "success" | "warning" | "danger" | "neutral"> = {
  completed: "success",
  modified: "warning",
  missed: "danger",
  upcoming: "neutral",
  unscored: "neutral",
};

function parseJson<T>(raw: string | null | undefined): T | null {
  if (!raw) return null;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

interface EntryBlockProps {
  entry: Entry;
  todayStr: string;
  compliance?: ComplianceDay;
  matchedActivity?: Activity;
  onUpdated: () => void;
}

function PlannedEntryBlock({ entry, todayStr, compliance, matchedActivity, onUpdated }: EntryBlockProps) {
  const units = useUnits();
  const [nutrition, setNutrition] = useState<NutritionData | null>(() => parseJson<NutritionData>(entry.nutrition_json));
  const [nutritionOpen, setNutritionOpen] = useState(false);
  const [nutritionLoading, setNutritionLoading] = useState(false);
  const [nutritionError, setNutritionError] = useState<string | null>(null);

  const [routeAnalysis, setRouteAnalysis] = useState<RouteAnalysis | null>(() =>
    parseJson<RouteAnalysis>(entry.route_analysis_json),
  );
  const [routeOpen, setRouteOpen] = useState(false);
  const [routeLoading, setRouteLoading] = useState(false);
  const [routeError, setRouteError] = useState<string | null>(null);

  useEffect(() => {
    setNutrition(parseJson<NutritionData>(entry.nutrition_json));
  }, [entry.nutrition_json]);

  useEffect(() => {
    setRouteAnalysis(parseJson<RouteAnalysis>(entry.route_analysis_json));
  }, [entry.route_analysis_json]);

  const isWorkout = entry.kind === "workout";
  const isRace = entry.kind === "race";
  const isEvent = entry.kind === "event";
  const canHaveNutrition = (isWorkout || isRace || isEvent) && entry.workout_type !== "Yoga";
  const canHaveRoute = (isRace || isEvent)
    ? (entry.sport ?? "run") !== "other"
    : isWorkout && ROUTE_CAPABLE_WORKOUT_TYPES.has(entry.workout_type);
  const hasStructure = Boolean(entry.structure || entry.structure_text);

  async function handleNutrition(force = false) {
    if (nutrition && !force) {
      setNutritionOpen((open) => !open);
      return;
    }
    setNutritionLoading(true);
    setNutritionError(null);
    setNutritionOpen(true);
    try {
      const data = await fetchJson<NutritionData>(`/api/calendar/entries/${entry.id}/nutrition`, {
        method: "POST",
      });
      setNutrition(data);
      onUpdated();
    } catch (e) {
      setNutritionError(e instanceof Error ? e.message : "Couldn't get nutrition advice.");
    } finally {
      setNutritionLoading(false);
    }
  }

  async function handleRouteCheck(force = false) {
    if (routeAnalysis && !force) {
      setRouteOpen((open) => !open);
      return;
    }
    setRouteLoading(true);
    setRouteError(null);
    setRouteOpen(true);
    try {
      const data = await fetchJson<RouteAnalysis>(
        `/api/calendar/entries/${entry.id}/analyze-route${force ? "?force=true" : ""}`,
        { method: "POST" },
      );
      setRouteAnalysis(data);
      onUpdated();
    } catch (e) {
      setRouteError(e instanceof Error ? e.message : "Failed to analyze route.");
    } finally {
      setRouteLoading(false);
    }
  }

  function handleAskCoach() {
    const label = isRace || isEvent ? entry.title || entry.workout_type : entry.workout_type;
    const isCompleted =
      Boolean(matchedActivity) ||
      compliance?.status === "completed" ||
      compliance?.status === "modified" ||
      compliance?.matched_activity_id != null;
    const draft = isCompleted
      ? `How did today's ${label} go compared with the plan, and should anything change for the rest of this week?`
      : isRace
        ? `I have ${label} today. Any final pacing, fueling, or mindset cues?`
        : isEvent
          ? `I have ${label} today. Any pacing, fueling, or approach cues?`
          : `Tell me about today's planned ${label}: what is the goal, and how should I pace and fuel it?`;
    try {
      sessionStorage.setItem(PENDING_CHAT_DRAFT_KEY, draft);
    } catch { /* best-effort */ }
    if (matchedActivity) {
      handOffActivity(matchedActivity);
    } else if (compliance?.matched_activity_id != null) {
      handOffActivity({
        id: compliance.matched_activity_id,
        name: label,
        date: todayStr,
        sport_type: null,
        deep_dive_report: null,
      });
    }
    navigate("chat");
  }

  const colorCls = WORKOUT_COLORS[entry.workout_type] ?? FALLBACK_WORKOUT_COLOR;
  const heading = isRace
    ? `🏁 ${entry.title || "Race"}`
    : isEvent
      ? `★ ${entry.title || "Event"}`
      : isWorkout || entry.kind === "rest"
        ? entry.workout_type
        : entry.title || entry.workout_type;

  const goalLabel = (entry.goal_time_s ? formatGoalTime(entry.goal_time_s) : null) || entry.goal_text || null;
  const verdictStyle = routeAnalysis
    ? VERDICT_STYLES[routeAnalysis.verdict] ?? VERDICT_STYLES.needs_info
    : null;

  return (
    <div className="space-y-3 rounded-lg border border-gray-800/80 bg-gray-950/60 p-3.5">
      {/* Title & Status */}
      <div className="flex items-start justify-between gap-2 flex-wrap">
        <div className={`inline-flex items-center gap-2 rounded-md border px-2.5 py-1 text-sm font-medium ${colorCls}`}>
          <span>{heading}</span>
          {entry.intensity && entry.intensity !== "rest" && (
            <span className="text-xs opacity-75 capitalize">· {entry.intensity}</span>
          )}
        </div>
        {compliance && (
          <Badge tone={COMPLIANCE_TONE[compliance.status]}>
            {COMPLIANCE_STATUS_LABELS[compliance.status] ?? compliance.status}
          </Badge>
        )}
      </div>

      {/* Measurements */}
      {(entry.distance_km || entry.duration_min || entry.elevation_m || goalLabel) && (
        <div className="flex flex-wrap gap-2">
          {entry.distance_km != null && entry.distance_km > 0 && (
            <div className="rounded-md bg-gray-800/80 px-2.5 py-1.5 text-xs">
              <span className="text-gray-500">Distance </span>
              <span className="font-medium text-gray-200">
                {units.fmt(entry.distance_km * 1000, "distance", { decimals: 1 })}
              </span>
            </div>
          )}
          {entry.duration_min != null && entry.duration_min > 0 && (
            <div className="rounded-md bg-gray-800/80 px-2.5 py-1.5 text-xs">
              <span className="text-gray-500">Duration </span>
              <span className="font-medium text-gray-200">
                {formatDuration(entry.duration_min * 60)}
              </span>
            </div>
          )}
          {entry.elevation_m != null && entry.elevation_m > 0 && (
            <div className="rounded-md bg-gray-800/80 px-2.5 py-1.5 text-xs">
              <span className="text-gray-500">Elevation </span>
              <span className="font-medium text-gray-200">
                {units.fmt(entry.elevation_m, "elevation")}
              </span>
            </div>
          )}
          {goalLabel && (
            <div className="rounded-md bg-gray-800/80 px-2.5 py-1.5 text-xs">
              <span className="text-gray-500">Goal </span>
              <span className="font-medium text-amber-300">{goalLabel}</span>
            </div>
          )}
        </div>
      )}

      {/* Objective / Notes */}
      {(entry.objective || entry.notes) && (
        <p className="text-xs text-gray-300 leading-relaxed">{entry.objective || entry.notes}</p>
      )}

      {/* Structured Workout */}
      {entry.structure_text && (
        <div className="rounded-md bg-gray-800/60 px-3 py-2 text-xs space-y-1">
          <div className="text-[11px] font-medium uppercase tracking-wide text-gray-500">
            Structured workout (% FTP)
          </div>
          <p className="text-gray-300 leading-relaxed">{entry.structure_text}</p>
        </div>
      )}

      {/* Matched Activity Note */}
      {(matchedActivity || compliance?.matched_activity_id != null) && (
        <div className="flex items-center justify-between gap-2 rounded-md border border-green-500/20 bg-green-500/10 px-2.5 py-1.5 text-xs">
          <span className="text-green-300 truncate">
            {matchedActivity ? (
              <>
                Logged: <span className="font-medium">{matchedActivity.name}</span>
              </>
            ) : (
              "Completed activity logged today"
            )}
          </span>
          <a
            href={hrefFor("activities", matchedActivity?.id ?? compliance?.matched_activity_id)}
            className="shrink-0 text-green-400 hover:underline"
          >
            View →
          </a>
        </div>
      )}

      {/* 1-click Action Bar */}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        {canHaveNutrition && (
          <Button
            variant="ghost"
            size="sm"
            loading={nutritionLoading}
            onClick={() => handleNutrition(false)}
          >
            {nutrition ? (nutritionOpen ? "Hide nutrition" : "Nutrition advice") : "Nutrition advice"}
          </Button>
        )}

        {canHaveRoute && entry.route_url && (
          <Button
            variant="ghost"
            size="sm"
            loading={routeLoading}
            onClick={() => handleRouteCheck(false)}
          >
            {routeAnalysis
              ? routeOpen
                ? "Hide route check"
                : verdictStyle?.label ?? "Route check"
              : "Check route"}
          </Button>
        )}

        {canHaveRoute && !entry.route_url && (
          <a
            href={hrefFor("calendar", todayStr)}
            className="inline-flex items-center rounded-md border border-gray-700 px-2.5 py-1 text-xs font-medium text-gray-400 hover:bg-gray-800 hover:text-gray-200 transition-colors"
          >
            + Add route
          </a>
        )}

        {hasStructure && (
          <a
            href={`/api/calendar/entries/${entry.id}/zwo`}
            download
            className="inline-flex items-center rounded-md border border-sky-500/30 bg-sky-500/10 px-2.5 py-1 text-xs font-medium text-sky-300 hover:bg-sky-500/20 transition-colors"
          >
            Download .zwo
          </a>
        )}

        {(isWorkout || isRace) && (
          <Button variant="ghost" size="sm" onClick={handleAskCoach}>
            Ask coach
          </Button>
        )}
      </div>

      {/* Inline Nutrition Panel */}
      {nutritionOpen && (
        <div className="rounded-lg border border-gray-800 bg-gray-900 p-3 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide text-gray-400">
              Nutrition Advice
            </span>
            {nutrition && (
              <button
                type="button"
                onClick={() => handleNutrition(true)}
                disabled={nutritionLoading}
                className="text-xs text-gray-500 hover:text-gray-300 disabled:opacity-50"
              >
                {nutritionLoading ? "Refreshing…" : "Refresh"}
              </button>
            )}
          </div>
          {nutritionError && <Notice tone="error">{nutritionError}</Notice>}
          {nutrition && (
            <>
              <div className="grid grid-cols-3 gap-2 text-center">
                {(["pre", "during", "post"] as const).map((phase) => (
                  <div key={phase} className="rounded-md bg-gray-800/80 p-2">
                    <div className="text-[10px] uppercase tracking-wide text-gray-500">{phase}</div>
                    <div className="mt-0.5 text-xs font-semibold text-gray-200">
                      {nutrition[`calories_${phase}` as keyof NutritionData] as number} kcal
                    </div>
                    <div className="text-[11px] text-blue-300">
                      {units.fmt(nutrition[`hydration_${phase}_ml` as keyof NutritionData] as number, "volume")}
                    </div>
                  </div>
                ))}
              </div>
              {nutrition.notes && (
                <p className="text-xs text-gray-400 leading-relaxed">{nutrition.notes}</p>
              )}
            </>
          )}
        </div>
      )}

      {/* Inline Route Check Panel */}
      {routeOpen && entry.route_url && (
        <div className="rounded-lg border border-gray-800 bg-gray-900 p-3 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-gray-400">
                Route Check
              </span>
              <a
                href={entry.route_url}
                target="_blank"
                rel="noreferrer"
                className="text-xs text-cyan-400 hover:text-cyan-300 underline"
              >
                View route ↗
              </a>
            </div>
            {routeAnalysis && (
              <button
                type="button"
                onClick={() => handleRouteCheck(true)}
                disabled={routeLoading}
                className="text-xs text-gray-500 hover:text-gray-300 disabled:opacity-50"
              >
                {routeLoading ? "Analyzing…" : "Refresh"}
              </button>
            )}
          </div>
          {routeError && <Notice tone="error">{routeError}</Notice>}
          {routeAnalysis && verdictStyle && (
            <div className={`rounded border px-3 py-2 text-xs ${verdictStyle.cls}`}>
              <div className="font-medium mb-1">{verdictStyle.label}</div>
              <p className="opacity-90 leading-relaxed">{routeAnalysis.explanation}</p>
              {routeAnalysis.suggestion && (
                <p className="opacity-90 leading-relaxed mt-1">
                  <span className="font-medium">Suggestion: </span>
                  {routeAnalysis.suggestion}
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

interface Props {
  todayStr: string;
  todayEntries: Entry[];
  nextPlanned: Entry | null;
  complianceByEntry: Record<number, ComplianceDay>;
  matchedActivities: Record<number, Activity>;
  isBlockedToday: boolean;
  onUpdated: () => void;
}

export default function TodaySessionCard({
  todayStr,
  todayEntries,
  nextPlanned,
  complianceByEntry,
  matchedActivities,
  isBlockedToday,
  onUpdated,
}: Props) {
  const theme = useTheme();
  const units = useUnits();

  const activeTraining = todayEntries.filter(
    (e) => e.kind === "workout" || e.kind === "race" || e.kind === "event",
  );
  const nonTraining = todayEntries.filter(
    (e) => e.kind !== "workout" && e.kind !== "race" && e.kind !== "event",
  );

  function planWithCoach() {
    try {
      sessionStorage.setItem(
        PENDING_CHAT_DRAFT_KEY,
        "I don't have a workout planned today. Based on my recent training load and upcoming schedule, what should I do today?",
      );
    } catch { /* best-effort */ }
    navigate("chat");
  }

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 sm:p-5 flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-gray-100">Today&apos;s Plan</h3>
        <a
          href={hrefFor("calendar", todayStr)}
          className={`text-xs ${theme.accentClass} hover:underline`}
        >
          Open in Calendar →
        </a>
      </div>

      {isBlockedToday && (
        <Notice tone="warning">Today is marked as a blocked day (no training).</Notice>
      )}

      {activeTraining.length > 0 ? (
        <div className="space-y-3">
          {activeTraining.map((entry) => (
            <PlannedEntryBlock
              key={entry.id}
              entry={entry}
              todayStr={todayStr}
              compliance={complianceByEntry[entry.id]}
              matchedActivity={matchedActivities[entry.id]}
              onUpdated={onUpdated}
            />
          ))}
          {nonTraining.map((entry) => (
            <div
              key={entry.id}
              className={`rounded-md border px-3 py-2 text-xs ${WORKOUT_COLORS[entry.workout_type] ?? FALLBACK_WORKOUT_COLOR}`}
            >
              <span className="font-medium">{entry.title || entry.workout_type}</span>
              {entry.notes && <span className="ml-2 opacity-80">{entry.notes}</span>}
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-3">
          {nonTraining.length > 0 ? (
            <div className="space-y-2">
              {nonTraining.map((entry) => (
                <div
                  key={entry.id}
                  className={`rounded-lg border px-3.5 py-2.5 ${WORKOUT_COLORS[entry.workout_type] ?? FALLBACK_WORKOUT_COLOR}`}
                >
                  <div className="text-sm font-medium">{entry.title || entry.workout_type}</div>
                  {entry.notes && <p className="mt-1 text-xs opacity-80">{entry.notes}</p>}
                </div>
              ))}
            </div>
          ) : (
            <div className="rounded-lg border border-dashed border-gray-800 bg-gray-950/40 px-4 py-4">
              <p className="text-sm font-medium text-gray-300">
                {isBlockedToday ? "No training scheduled today" : "Nothing planned for today"}
              </p>
              <p className="mt-1 text-xs text-gray-500">
                {isBlockedToday
                  ? "Enjoy the time off or unblock this day in the calendar."
                  : "Take a recovery day, add a session in Calendar, or ask your coach what fits best."}
              </p>
              {!isBlockedToday && (
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button variant="secondary" size="sm" onClick={planWithCoach}>
                    Plan today with coach
                  </Button>
                  <a
                    href={hrefFor("calendar", todayStr)}
                    className="inline-flex items-center rounded-md border border-gray-700 px-3 py-1 text-xs font-medium text-gray-300 hover:bg-gray-800 transition-colors"
                  >
                    Add on Calendar
                  </a>
                </div>
              )}
            </div>
          )}

          {/* Subtle next upcoming session preview */}
          {nextPlanned && (
            <a
              href={hrefFor("calendar", nextPlanned.date)}
              className="block rounded-lg border border-gray-800/80 bg-gray-950/60 px-3.5 py-2.5 hover:border-gray-700 transition-colors"
            >
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="text-gray-500 uppercase tracking-wide font-medium">Next up</span>
                <span className="text-gray-400">{formatDate(nextPlanned.date, "weekday")}</span>
              </div>
              <div className="mt-1 flex items-center gap-2 flex-wrap">
                <span className="text-sm font-medium text-gray-200">
                  {nextPlanned.kind === "race"
                    ? `🏁 ${nextPlanned.title || "Race"}`
                    : nextPlanned.kind === "event"
                      ? `★ ${nextPlanned.title || "Event"}`
                      : nextPlanned.workout_type}
                </span>
                <span className="text-xs text-gray-400">
                  {[
                    nextPlanned.distance_km
                      ? units.fmt(nextPlanned.distance_km * 1000, "distance", { decimals: 1 })
                      : null,
                    nextPlanned.duration_min ? formatDuration(nextPlanned.duration_min * 60) : null,
                    nextPlanned.intensity && nextPlanned.intensity !== "rest" ? nextPlanned.intensity : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </div>
            </a>
          )}
        </div>
      )}
    </section>
  );
}
