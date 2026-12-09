import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { hrefFor, navigate } from "../../nav";
import { useUnits } from "../../UnitsContext";
import Button from "../../ui/Button";
import { fetchJson, jsonBody } from "../../ui/api";
import { formatDate, formatDuration } from "../../ui/format";
import { Notice } from "../../ui/states";
import { useTheme, type Mode } from "../../ui/theme";
import { sportGroup } from "../activityLabels";
import { handOffActivity } from "../chatActivityHandoff";

export interface DashboardActivity {
  id: number;
  name: string | null;
  date: string | null;
  distance_m: number | null;
  moving_time_s: number | null;
  avg_pace_s_per_km: number | null;
  avg_hr: number | null;
  elevation_gain_m: number | null;
  sport_type: string | null;
  perceived_exertion: number | null;
  user_notes: string | null;
  analysis_summary: string | null;
  analysis_status: string | null;
  cardiac_decoupling_pct: number | null;
  effort_efficiency_score: number | null;
  deep_dive_report: string | null;
  deep_dive_completed_at: string | null;
  deep_dive_model: string | null;
  exercises_json?: string | null;
  total_volume_kg?: number | null;
  total_sets?: number | null;
}

const RPE_SCALE = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] as const;

function DecouplingPill({ val }: { val: number | null }) {
  if (val === null) return null;
  const cls =
    val < 5
      ? "bg-green-900/80 text-green-300"
      : val < 10
        ? "bg-yellow-900/80 text-yellow-300"
        : "bg-red-900/80 text-red-300";
  return (
    <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${cls}`} title="Cardiac decoupling">
      {val.toFixed(1)}% CD
    </span>
  );
}

function EfficiencyPill({ val }: { val: number | null }) {
  if (val === null) return null;
  const cls =
    val > 66
      ? "bg-green-900/80 text-green-300"
      : val >= 33
        ? "bg-yellow-900/80 text-yellow-300"
        : "bg-red-900/80 text-red-300";
  return (
    <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${cls}`} title="Effort efficiency score">
      {Math.round(val)} EFF
    </span>
  );
}

function exerciseCount(raw: string | null | undefined): number {
  if (!raw) return 0;
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.length : 0;
  } catch {
    return 0;
  }
}

interface Props {
  mode: Mode;
  activity: DashboardActivity | null;
  onActivityUpdated: (updated: Partial<DashboardActivity> & { id: number }) => void;
}

export default function RecentActivityCard({ mode, activity, onActivityUpdated }: Props) {
  const theme = useTheme();
  const units = useUnits();

  const [rpe, setRpe] = useState<number | null>(activity?.perceived_exertion ?? null);
  const [notes, setNotes] = useState(activity?.user_notes ?? "");
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const [deepDiveOpen, setDeepDiveOpen] = useState(false);
  const [deepDiveLoading, setDeepDiveLoading] = useState(false);
  const [deepDiveError, setDeepDiveError] = useState<string | null>(null);

  const activeIdRef = useRef<number | null>(activity?.id ?? null);
  activeIdRef.current = activity?.id ?? null;
  const notesRef = useRef(notes);
  notesRef.current = notes;
  const rpeRef = useRef(rpe);
  rpeRef.current = rpe;
  const lastPropsRef = useRef<{ id: number | null; notes: string; rpe: number | null }>({
    id: activity?.id ?? null,
    notes: activity?.user_notes ?? "",
    rpe: activity?.perceived_exertion ?? null,
  });

  // Sync draft inputs when switching activities, or when persisted props change externally
  // while the field isn't dirty (so typing during an in-flight save is never overwritten).
  useEffect(() => {
    const nextId = activity?.id ?? null;
    const nextNotes = activity?.user_notes ?? "";
    const nextRpe = activity?.perceived_exertion ?? null;
    const prev = lastPropsRef.current;

    if (nextId !== prev.id) {
      setNotes(nextNotes);
      setRpe(nextRpe);
    } else {
      if (nextNotes !== prev.notes && notesRef.current === prev.notes) {
        setNotes(nextNotes);
      }
      if (nextRpe !== prev.rpe && rpeRef.current === prev.rpe) {
        setRpe(nextRpe);
      }
    }
    lastPropsRef.current = { id: nextId, notes: nextNotes, rpe: nextRpe };
  }, [activity?.id, activity?.perceived_exertion, activity?.user_notes]);

  useEffect(() => {
    setSavedMsg(false);
    setSaveError(null);
    setDeepDiveOpen(false);
    setDeepDiveLoading(false);
    setDeepDiveError(null);
  }, [activity?.id]);

  if (!activity) {
    return (
      <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 sm:p-5 flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-gray-100">
            {mode === "lifting" ? "Most Recent Session" : "Most Recent Activity"}
          </h3>
          <a href={hrefFor("activities")} className={`text-xs ${theme.accentClass} hover:underline`}>
            All {mode === "lifting" ? "sessions" : "activities"} →
          </a>
        </div>
        <div className="rounded-lg border border-dashed border-gray-800 bg-gray-950/40 px-4 py-6 text-center">
          <p className="text-sm text-gray-400">
            No {mode === "lifting" ? "lifting sessions" : "activities"} logged for {theme.name} mode yet.
          </p>
          <p className="mt-1 text-xs text-gray-500">Hit &ldquo;Sync now&rdquo; above to pull your latest workouts.</p>
        </div>
      </section>
    );
  }

  const isLifting =
    mode === "lifting" || activity.sport_type === "WeightTraining" || Boolean(activity.exercises_json);
  const isRide = sportGroup(activity.sport_type) === "ride";
  const hasDirtyNotes =
    notes !== (activity.user_notes ?? "") || rpe !== (activity.perceived_exertion ?? null);

  async function handleSave() {
    if (!activity) return;
    const targetId = activity.id;
    const sentNotes = notes;
    const sentRpe = rpe;
    const rpeChanged = sentRpe !== (activity.perceived_exertion ?? null);
    const payload: { notes: string; perceived_exertion?: number | null } = { notes: sentNotes };
    if (rpeChanged) payload.perceived_exertion = sentRpe;

    setSaving(true);
    setSavedMsg(false);
    setSaveError(null);
    try {
      await fetchJson<void>(
        `/api/activities/${targetId}/notes`,
        jsonBody("PATCH", payload),
      );
      const patch: Partial<DashboardActivity> & { id: number } = { id: targetId, user_notes: sentNotes };
      if (rpeChanged) patch.perceived_exertion = sentRpe;
      onActivityUpdated(patch);
      if (activeIdRef.current === targetId && notesRef.current === sentNotes && rpeRef.current === sentRpe) {
        setSavedMsg(true);
      }
    } catch (e) {
      if (activeIdRef.current === targetId) {
        setSaveError(e instanceof Error ? e.message : "Couldn't save notes.");
      }
    } finally {
      if (activeIdRef.current === targetId) setSaving(false);
    }
  }

  async function handleDeepDive(force = false) {
    if (!activity) return;
    const targetId = activity.id;
    if (activity.deep_dive_report && !force) {
      setDeepDiveOpen((open) => !open);
      return;
    }
    setDeepDiveLoading(true);
    setDeepDiveError(null);
    setDeepDiveOpen(true);
    try {
      const data = await fetchJson<{ report: string; completed_at: string | null; model: string | null }>(
        `/api/activities/${targetId}/deep-dive${force ? "?force=true" : ""}`,
        { method: "POST" },
      );
      onActivityUpdated({
        id: targetId,
        deep_dive_report: data.report,
        deep_dive_completed_at: data.completed_at,
        deep_dive_model: data.model,
      });
    } catch (e) {
      if (activeIdRef.current === targetId) {
        setDeepDiveError(e instanceof Error ? e.message : "Deep dive failed.");
      }
    } finally {
      if (activeIdRef.current === targetId) setDeepDiveLoading(false);
    }
  }

  function handleDiscuss() {
    if (!activity) return;
    handOffActivity(activity);
    navigate("chat");
  }

  const exercises = isLifting ? exerciseCount(activity.exercises_json) : 0;

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 sm:p-5 flex flex-col gap-3.5">
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="text-sm font-semibold text-gray-100">
              {isLifting ? "Most Recent Session" : "Most Recent Activity"}
            </h3>
            {activity.sport_type && (
              <span className="rounded bg-gray-800 px-1.5 py-0.5 text-[10px] font-medium text-gray-400">
                {activity.sport_type}
              </span>
            )}
          </div>
          <a
            href={hrefFor("activities", activity.id)}
            className="mt-1 block text-base font-semibold text-gray-100 hover:underline truncate"
            title={activity.name ?? "Untitled"}
          >
            {activity.name || "Untitled"}
          </a>
          <p className="text-xs text-gray-500">{formatDate(activity.date, "weekday")}</p>
        </div>
        <a
          href={hrefFor("activities", activity.id)}
          className={`shrink-0 text-xs ${theme.accentClass} hover:underline`}
        >
          Details →
        </a>
      </div>

      {/* Key Stats */}
      {isLifting ? (
        <div className="grid grid-cols-3 gap-2">
          <div className="rounded-lg bg-gray-800/70 px-3 py-2">
            <div className="text-[11px] text-gray-500">Volume</div>
            <div className="text-sm font-semibold text-gray-100">
              {activity.total_volume_kg != null ? units.fmt(activity.total_volume_kg, "mass") : "—"}
            </div>
          </div>
          <div className="rounded-lg bg-gray-800/70 px-3 py-2">
            <div className="text-[11px] text-gray-500">Sets</div>
            <div className="text-sm font-semibold text-gray-100">
              {activity.total_sets ?? "—"}
              {exercises > 0 && <span className="text-xs font-normal text-gray-500"> · {exercises} ex</span>}
            </div>
          </div>
          <div className="rounded-lg bg-gray-800/70 px-3 py-2">
            <div className="text-[11px] text-gray-500">Time</div>
            <div className="text-sm font-semibold text-gray-100">
              {formatDuration(activity.moving_time_s)}
            </div>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          <div className="rounded-lg bg-gray-800/70 px-3 py-2">
            <div className="text-[11px] text-gray-500">Distance</div>
            <div className="text-sm font-semibold text-gray-100">
              {activity.distance_m != null && activity.distance_m > 0
                ? units.fmt(activity.distance_m, "distance", { decimals: 2 })
                : "—"}
            </div>
          </div>
          <div className="rounded-lg bg-gray-800/70 px-3 py-2">
            <div className="text-[11px] text-gray-500">{isRide ? "Speed" : "Pace"}</div>
            <div className="text-sm font-semibold text-gray-100">
              {isRide
                ? units.fmtSpeed(activity.avg_pace_s_per_km)
                : activity.avg_pace_s_per_km
                  ? units.fmt(activity.avg_pace_s_per_km, "pace")
                  : "—"}
            </div>
          </div>
          <div className="rounded-lg bg-gray-800/70 px-3 py-2">
            <div className="text-[11px] text-gray-500">Avg HR</div>
            <div className="text-sm font-semibold text-gray-100">
              {activity.avg_hr != null ? `${Math.round(activity.avg_hr)} bpm` : "—"}
            </div>
          </div>
          <div className="rounded-lg bg-gray-800/70 px-3 py-2">
            <div className="text-[11px] text-gray-500">
              {activity.elevation_gain_m != null && activity.elevation_gain_m > 0 ? "Elevation" : "Time"}
            </div>
            <div className="text-sm font-semibold text-gray-100">
              {activity.elevation_gain_m != null && activity.elevation_gain_m > 0
                ? units.fmt(activity.elevation_gain_m, "elevation")
                : formatDuration(activity.moving_time_s)}
            </div>
          </div>
        </div>
      )}

      {/* Analysis Badges & Summary */}
      {!isLifting && (activity.cardiac_decoupling_pct !== null || activity.effort_efficiency_score !== null || activity.analysis_summary) && (
        <div className="space-y-1.5">
          {(activity.cardiac_decoupling_pct !== null || activity.effort_efficiency_score !== null) && (
            <div className="flex flex-wrap items-center gap-1.5">
              <DecouplingPill val={activity.cardiac_decoupling_pct} />
              <EfficiencyPill val={activity.effort_efficiency_score} />
            </div>
          )}
          {activity.analysis_summary && (
            <p className="text-xs text-gray-400 leading-relaxed line-clamp-2">
              {activity.analysis_summary}
            </p>
          )}
        </div>
      )}

      {/* Quick Inline RPE + Note */}
      <div className="space-y-2 rounded-lg border border-gray-800/80 bg-gray-950/60 p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-gray-400">How did it feel? (RPE 1–10)</span>
          <span className="text-xs text-gray-500">
            {rpe !== null ? (
              <span className={`font-medium ${theme.accentClass}`}>RPE {rpe}/10</span>
            ) : (
              "Optional"
            )}
          </span>
        </div>
        <div className="grid grid-cols-5 sm:grid-cols-10 gap-1" role="group" aria-label="Perceived exertion (1 to 10)">
          {RPE_SCALE.map((n) => {
            const active = rpe === n;
            return (
              <button
                key={n}
                type="button"
                onClick={() => {
                  setRpe((prev) => (prev === n ? null : n));
                  setSavedMsg(false);
                }}
                aria-pressed={active}
                className={`h-8 rounded text-xs font-medium transition-colors ${
                  active
                    ? `${theme.accentButton} text-white`
                    : "bg-gray-800 text-gray-400 hover:bg-gray-700 hover:text-gray-100"
                }`}
              >
                {n}
              </button>
            );
          })}
        </div>

        <textarea
          value={notes}
          onChange={(e) => {
            setNotes(e.target.value);
            setSavedMsg(false);
          }}
          rows={2}
          aria-label="Activity notes"
          placeholder="Quick note for your coach & deep dive (legs, weather, fueling…)"
          className={`w-full rounded-md bg-gray-900 border border-gray-700 px-2.5 py-1.5 text-xs text-gray-200 placeholder-gray-600 resize-y focus:outline-none ${theme.accentFocus}`}
        />

        <div className="flex items-center gap-2.5 flex-wrap">
          <Button
            variant={hasDirtyNotes ? "primary" : "secondary"}
            size="sm"
            loading={saving}
            onClick={handleSave}
          >
            {saving ? "Saving…" : "Save"}
          </Button>
          {savedMsg && <span className="text-xs text-green-400">Saved</span>}
          {saveError && (
            <span role="alert" className="text-xs text-red-400">
              {saveError}
            </span>
          )}
        </div>
      </div>

      {/* Deep Dive + Discuss in Chat Actions */}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant={activity.deep_dive_report ? "secondary" : "primary"}
          size="sm"
          loading={deepDiveLoading}
          onClick={() => handleDeepDive(false)}
        >
          {deepDiveLoading
            ? "Analyzing…"
            : activity.deep_dive_report
              ? deepDiveOpen
                ? "Hide Deep Dive"
                : "View Deep Dive"
              : "Run Deep Dive"}
        </Button>

        {activity.deep_dive_report && !deepDiveLoading && (
          <button
            type="button"
            onClick={() => handleDeepDive(true)}
            className="text-xs text-gray-500 hover:text-gray-300 px-1.5 py-1 transition-colors"
          >
            Regenerate
          </button>
        )}

        <Button variant="ghost" size="sm" onClick={handleDiscuss} className="ml-auto">
          Discuss in chat →
        </Button>
      </div>

      {deepDiveError && <Notice tone="error">{deepDiveError}</Notice>}

      {deepDiveOpen && activity.deep_dive_report && !deepDiveLoading && (
        <div className="rounded-lg border border-gray-800 bg-gray-950/80 p-3.5 space-y-2 max-h-96 overflow-y-auto">
          <div className="flex items-center justify-between gap-2 text-[11px] text-gray-500">
            <span className="font-semibold uppercase tracking-wide">Deep Dive Report</span>
            <div className="flex items-center gap-2">
              {activity.deep_dive_model && <span className="font-mono">{activity.deep_dive_model}</span>}
              <a href={hrefFor("activities", activity.id)} className={`${theme.accentClass} hover:underline`}>
                Full view →
              </a>
            </div>
          </div>
          <div className="coach-message text-xs text-gray-300 leading-relaxed">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{activity.deep_dive_report}</ReactMarkdown>
          </div>
        </div>
      )}
    </section>
  );
}
