import { hrefFor } from "../../nav";
import { WEEK_STATUS_TEXT, type Progress, type WeekStatus } from "../../progress/api";
import Badge from "../../ui/Badge";
import LoadRatioBar from "../../ui/LoadRatioBar";
import { formatDate } from "../../ui/format";
import { useTheme } from "../../ui/theme";
import type { TrainingState } from "../calendar/types";
import { loadZone, type SelectedRace } from "./prompts";

const WEEK_STATUS_TONE: Record<WeekStatus, "success" | "warning" | "danger" | "neutral"> = {
  hit: "success",
  on_track: "neutral",
  at_risk: "warning",
  lost: "danger",
  no_plan: "neutral",
};

interface Props {
  trainingState: TrainingState | null;
  nextRace: SelectedRace | null;
  progress: Progress | null;
}

export default function StatusStrip({ trainingState, nextRace, progress }: Props) {
  const theme = useTheme();

  const load = trainingState?.load;
  const zone = load ? loadZone(load.ratio, trainingState?.thresholds) : null;
  const unit = trainingState?.unit ?? "h";
  const conflictCount = trainingState?.conflicts?.length ?? 0;

  const streak = progress?.streak;
  const week = streak?.this_week;

  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
      {/* Next Race Countdown */}
      <a
        href={nextRace ? hrefFor("calendar", nextRace.date) : hrefFor("calendar")}
        className="rounded-xl border border-gray-800 bg-gray-900 p-4 hover:border-gray-700 transition-colors flex flex-col justify-between"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium uppercase tracking-wide text-gray-500">
            {nextRace?.isARace ? "Next A-Race" : "Next Race"}
          </span>
          {nextRace?.priority && (
            <Badge tone={nextRace.isARace ? "highlight" : "neutral"}>
              {nextRace.priority.toUpperCase()}-Race
            </Badge>
          )}
        </div>
        {nextRace ? (
          <div className="mt-1.5">
            <div className="flex items-baseline gap-2 flex-wrap">
              <span className={`text-xl font-bold ${theme.accentClass}`}>{nextRace.countdown}</span>
              <span className="text-xs text-gray-500">{formatDate(nextRace.date, "short")}</span>
            </div>
            <p className="mt-1 text-sm font-medium text-gray-200 truncate" title={nextRace.name}>
              {nextRace.name}
            </p>
            {(nextRace.target_time || nextRace.sport) && (
              <p className="mt-0.5 text-xs text-gray-500 truncate">
                {[
                  nextRace.sport && nextRace.sport !== "other" ? nextRace.sport : null,
                  nextRace.target_time ? `Goal ${nextRace.target_time}` : null,
                ].filter(Boolean).join(" · ")}
              </p>
            )}
          </div>
        ) : (
          <div className="mt-1.5">
            <div className="text-sm font-medium text-gray-400">No upcoming races</div>
            <p className="mt-1 text-xs text-gray-500">Add a race on the calendar →</p>
          </div>
        )}
      </a>

      {/* CTL / ATL / Ratio */}
      <a
        href={hrefFor("analytics")}
        className="rounded-xl border border-gray-800 bg-gray-900 p-4 hover:border-gray-700 transition-colors flex flex-col justify-between"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium uppercase tracking-wide text-gray-500">Training Load</span>
          {zone && <Badge tone={zone.tone}>{zone.label}</Badge>}
        </div>
        {load && load.ctl !== null && load.atl !== null ? (
          <div className="mt-1.5">
            <div className="flex items-baseline gap-2">
              <span className={`text-xl font-bold leading-tight tabular-nums ${zone?.colorClass ?? "text-gray-200"}`}>
                {load.ratio !== null ? load.ratio.toFixed(2) : "—"}
              </span>
              <span className="text-xs text-gray-500">load ratio</span>
            </div>
            {load.ratio !== null && (
              <LoadRatioBar
                ratio={load.ratio}
                thresholds={trainingState?.thresholds}
                showLabels
                showValue
                className="mt-1.5"
              />
            )}
            <div className="mt-2 pt-1.5 border-t border-gray-800/80 flex items-center gap-3 text-xs text-gray-500 tabular-nums">
              <span>
                CTL <b className="font-medium text-blue-400">{load.ctl.toFixed(1)}</b> {unit}/d
              </span>
              <span>
                ATL <b className="font-medium text-red-400">{load.atl.toFixed(1)}</b> {unit}/d
              </span>
            </div>
            {conflictCount > 0 && (
              <p className="mt-1.5 text-xs text-amber-400 truncate">
                ⚠ {conflictCount} plan {conflictCount === 1 ? "advisory" : "advisories"}
              </p>
            )}
          </div>
        ) : (
          <div className="mt-1.5">
            <div className="text-sm font-medium text-gray-400">Building baseline</div>
            <p className="mt-1 text-xs text-gray-500">CTL &amp; ATL unlock after 28 days of history</p>
          </div>
        )}
      </a>

      {/* Plan Streak */}
      <a
        href={hrefFor("analytics", "progress")}
        className="rounded-xl border border-gray-800 bg-gray-900 p-4 hover:border-gray-700 transition-colors flex flex-col justify-between"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium uppercase tracking-wide text-gray-500">Plan Streak</span>
          {week && <Badge tone={WEEK_STATUS_TONE[week.status]}>{WEEK_STATUS_TEXT[week.status]}</Badge>}
        </div>
        {streak ? (
          <div className="mt-1.5">
            <div className="flex items-baseline gap-2">
              <span className="text-xl font-bold text-gray-100">{streak.weeks}</span>
              <span className="text-sm text-gray-400">week{streak.weeks === 1 ? "" : "s"}</span>
              {streak.best_weeks > 0 && (
                <span className="text-xs text-gray-500 ml-auto">Best {streak.best_weeks}w</span>
              )}
            </div>
            {week && week.status !== "no_plan" ? (
              <p className="mt-1 text-xs text-gray-500">
                This week: {week.done} done
                {week.missed > 0 ? `, ${week.missed} missed` : ""}
                {week.upcoming > 0 ? `, ${week.upcoming} to go` : ""}
              </p>
            ) : (
              <p className="mt-1 text-xs text-gray-500">Plan workouts to start a streak →</p>
            )}
          </div>
        ) : (
          <div className="mt-1.5">
            <div className="text-sm text-gray-500">—</div>
          </div>
        )}
      </a>
    </div>
  );
}
