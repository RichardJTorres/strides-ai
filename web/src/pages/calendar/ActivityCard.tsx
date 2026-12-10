import { useEffect, useState } from "react";
import { hrefFor } from "../../nav";
import { saveActivityRpe } from "../../readiness/api";
import RpeSelector from "../../readiness/RpeSelector";
import { formatRpe, rpeLabel } from "../../readiness/types";
import { formatDuration } from "../../ui/format";
import { useUnits } from "../../UnitsContext";
import { RUN_TYPES } from "./constants";
import type { Activity } from "./types";

/** One recorded activity, as shown in the day panel. */
export default function ActivityCard({
  activity: a,
  onRpeChange,
}: {
  activity: Activity;
  onRpeChange?: (activityId: number, rpe: number | null) => void;
}) {
  const units = useUnits();
  const isRun = RUN_TYPES.has(a.sport_type);
  const [rpe, setRpe] = useState<number | null>(a.perceived_exertion ?? null);
  const [editingRpe, setEditingRpe] = useState(false);
  const [rpeSaving, setRpeSaving] = useState(false);
  const [rpeError, setRpeError] = useState<string | null>(null);

  useEffect(() => {
    setRpe(a.perceived_exertion ?? null);
    setEditingRpe(false);
    setRpeError(null);
  }, [a.id, a.perceived_exertion]);

  async function handleRpeChange(next: number | null) {
    setRpeSaving(true);
    setRpeError(null);
    try {
      await saveActivityRpe(a.id, next);
      setRpe(next);
      onRpeChange?.(a.id, next);
      setEditingRpe(false);
    } catch {
      setRpeError("Couldn't save RPE.");
    } finally {
      setRpeSaving(false);
    }
  }

  return (
    <div className="bg-gray-800/60 rounded p-2 border border-gray-700/50 space-y-1">
      <a
        href={hrefFor("activities", a.id)}
        className="block text-xs font-medium text-gray-200 truncate hover:underline"
        title="Open in Activities"
      >{a.name}</a>
      <div className="text-xs text-gray-500">{a.sport_type}</div>
      <div className="grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs">
        <span className="text-gray-500">Distance</span>
        <span className="text-gray-300">{units.fmt(a.distance_m ?? 0, "distance")}</span>
        <span className="text-gray-500">Duration</span>
        <span className="text-gray-300">{formatDuration(a.moving_time_s)}</span>
        {isRun && a.avg_pace_s_per_km && (
          <>
            <span className="text-gray-500">Pace</span>
            <span className="text-gray-300">{units.fmt(a.avg_pace_s_per_km, "pace")}</span>
          </>
        )}
        {a.avg_hr && (
          <>
            <span className="text-gray-500">Avg HR</span>
            <span className="text-gray-300">{Math.round(a.avg_hr)} bpm</span>
          </>
        )}
        {a.elevation_gain_m != null && (
          <>
            <span className="text-gray-500">Elevation</span>
            <span className="text-gray-300">{units.fmt(a.elevation_gain_m, "elevation")}</span>
          </>
        )}
        <span className="text-gray-500">RPE</span>
        <span className="text-gray-300 flex items-center gap-1.5">
          {rpe != null ? `${formatRpe(rpe)}/10${rpeLabel(rpe) ? ` (${rpeLabel(rpe)})` : ""}` : "—"}
          <button
            type="button"
            onClick={() => setEditingRpe((v) => !v)}
            className="text-[11px] text-gray-500 hover:text-gray-300 underline"
          >
            {editingRpe ? "close" : rpe != null ? "edit" : "log"}
          </button>
        </span>
      </div>
      {editingRpe && (
        <div className="pt-1.5 border-t border-gray-700/60">
          <RpeSelector
            value={rpe}
            onChange={handleRpeChange}
            saving={rpeSaving}
            error={rpeError}
            compact
          />
        </div>
      )}
    </div>
  );
}
