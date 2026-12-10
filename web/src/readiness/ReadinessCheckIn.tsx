import { useEffect, useState } from "react";
import Button from "../ui/Button";
import { deleteReadinessDay, saveReadinessDay } from "./api";
import {
  hasAnyReadinessValue,
  hrvDeltaLabel,
  rhrDeltaLabel,
  SLEEP_SCALE,
  SORENESS_SCALE,
  type DailyReadiness,
  type ReadinessBaselines,
  type ReadinessPayload,
} from "./types";

interface Props {
  date: string;
  initial: DailyReadiness | null;
  baselines?: ReadinessBaselines | null;
  onSaved: (entry: DailyReadiness, baselines: ReadinessBaselines) => void;
  onDeleted?: () => void;
  onCancel?: () => void;
  compact?: boolean;
}

function parseIntOrNull(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? Math.round(n) : NaN;
}

function parseFloatOrNull(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? Math.round(n * 10) / 10 : NaN;
}

/** 10-second daily readiness check-in form (sleep, legs/soreness, flags, optional RHR/HRV & note). */
export default function ReadinessCheckIn({
  date,
  initial,
  baselines,
  onSaved,
  onDeleted,
  onCancel,
  compact = false,
}: Props) {
  const [sleep, setSleep] = useState<number | null>(initial?.sleep_quality ?? null);
  const [soreness, setSoreness] = useState<number | null>(initial?.soreness ?? null);
  const [rhr, setRhr] = useState<string>(initial?.resting_hr != null ? String(initial.resting_hr) : "");
  const [hrv, setHrv] = useState<string>(initial?.hrv_ms != null ? String(initial.hrv_ms) : "");
  const [niggle, setNiggle] = useState<boolean>(initial?.niggle ?? false);
  const [illness, setIllness] = useState<boolean>(initial?.illness ?? false);
  const [notes, setNotes] = useState<string>(initial?.notes ?? "");
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setSleep(initial?.sleep_quality ?? null);
    setSoreness(initial?.soreness ?? null);
    setRhr(initial?.resting_hr != null ? String(initial.resting_hr) : "");
    setHrv(initial?.hrv_ms != null ? String(initial.hrv_ms) : "");
    setNiggle(initial?.niggle ?? false);
    setIllness(initial?.illness ?? false);
    setNotes(initial?.notes ?? "");
    setError(null);
  }, [date, initial]);

  const parsedRhr = parseIntOrNull(rhr);
  const parsedHrv = parseFloatOrNull(hrv);
  const rhrHint =
    parsedRhr != null && !Number.isNaN(parsedRhr)
      ? rhrDeltaLabel(parsedRhr, baselines)
      : baselines?.resting_hr_median != null
        ? `28d median: ${Math.round(baselines.resting_hr_median)} bpm`
        : null;
  const hrvHint =
    parsedHrv != null && !Number.isNaN(parsedHrv)
      ? hrvDeltaLabel(parsedHrv, baselines)
      : baselines?.hrv_ms_median != null
        ? `28d median: ${Math.round(baselines.hrv_ms_median)} ms`
        : null;

  async function handleSave() {
    setError(null);
    if (Number.isNaN(parsedRhr) || (parsedRhr !== null && (parsedRhr < 25 || parsedRhr > 150))) {
      setError("Resting HR must be between 25 and 150 bpm.");
      return;
    }
    if (Number.isNaN(parsedHrv) || (parsedHrv !== null && (parsedHrv < 1 || parsedHrv > 300))) {
      setError("HRV must be between 1 and 300 ms.");
      return;
    }
    const payload: ReadinessPayload = {
      sleep_quality: sleep,
      soreness,
      resting_hr: parsedRhr,
      hrv_ms: parsedHrv,
      niggle,
      illness,
      notes: notes.trim() || null,
    };
    if (!hasAnyReadinessValue(payload)) {
      setError("Pick at least one rating, flag, biometric, or note.");
      return;
    }
    setSaving(true);
    try {
      const res = await saveReadinessDay(date, payload);
      if (res.entry) onSaved(res.entry, res.baselines);
    } catch {
      setError("Couldn't save check-in. Try again.");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    setError(null);
    setDeleting(true);
    try {
      await deleteReadinessDay(date);
      onDeleted?.();
    } catch {
      setError("Couldn't clear check-in. Try again.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className={compact ? "space-y-3" : "space-y-3.5"}>
      {/* Sleep quality 1–5 */}
      <div className="space-y-1">
        <div className="flex items-center justify-between text-xs">
          <span className="text-gray-400 font-medium">Sleep quality</span>
          {sleep != null && (
            <span className="text-gray-300">
              {sleep}/5 · {SLEEP_SCALE[sleep - 1].label}
            </span>
          )}
        </div>
        <div className="grid grid-cols-5 gap-1" role="group" aria-label="Sleep quality 1 to 5">
          {SLEEP_SCALE.map((s) => {
            const active = sleep === s.value;
            const tone =
              !active
                ? "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200"
                : s.value >= 4
                  ? "bg-emerald-500/20 border-emerald-400 text-emerald-200 font-medium"
                  : s.value === 3
                    ? "bg-sky-500/20 border-sky-400 text-sky-200 font-medium"
                    : "bg-amber-500/20 border-amber-400 text-amber-200 font-medium";
            return (
              <button
                key={s.value}
                type="button"
                aria-pressed={active}
                onClick={() => setSleep(active ? null : s.value)}
                className={`rounded border px-1 py-1 text-xs transition-colors ${tone}`}
              >
                <span className="font-semibold">{s.value}</span>{" "}
                <span className="hidden sm:inline text-[11px] opacity-80">{s.short}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Legs / Soreness 1–5 */}
      <div className="space-y-1">
        <div className="flex items-center justify-between text-xs">
          <span className="text-gray-400 font-medium">Legs / Soreness</span>
          {soreness != null && (
            <span className="text-gray-300">
              {soreness}/5 · {SORENESS_SCALE[soreness - 1].label}
            </span>
          )}
        </div>
        <div className="grid grid-cols-5 gap-1" role="group" aria-label="Leg soreness 1 to 5">
          {SORENESS_SCALE.map((s) => {
            const active = soreness === s.value;
            const tone =
              !active
                ? "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200"
                : s.value <= 2
                  ? "bg-emerald-500/20 border-emerald-400 text-emerald-200 font-medium"
                  : s.value === 3
                    ? "bg-sky-500/20 border-sky-400 text-sky-200 font-medium"
                    : s.value === 4
                      ? "bg-amber-500/20 border-amber-400 text-amber-200 font-medium"
                      : "bg-red-500/20 border-red-400 text-red-200 font-medium";
            return (
              <button
                key={s.value}
                type="button"
                aria-pressed={active}
                onClick={() => setSoreness(active ? null : s.value)}
                className={`rounded border px-1 py-1 text-xs transition-colors ${tone}`}
              >
                <span className="font-semibold">{s.value}</span>{" "}
                <span className="hidden sm:inline text-[11px] opacity-80">{s.short}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Flags + Optional biometrics */}
      <div className="flex flex-wrap items-start gap-2">
        <button
          type="button"
          aria-pressed={niggle}
          onClick={() => setNiggle((v) => !v)}
          className={`rounded-md border px-2.5 py-1 text-xs transition-colors ${
            niggle
              ? "bg-amber-500/20 border-amber-400 text-amber-200 font-medium"
              : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200"
          }`}
        >
          {niggle ? "✓ Niggle" : "+ Niggle"}
        </button>
        <button
          type="button"
          aria-pressed={illness}
          onClick={() => setIllness((v) => !v)}
          className={`rounded-md border px-2.5 py-1 text-xs transition-colors ${
            illness
              ? "bg-red-500/20 border-red-400 text-red-200 font-medium"
              : "bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200"
          }`}
        >
          {illness ? "✓ Illness" : "+ Illness"}
        </button>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="block text-[11px] text-gray-500 mb-0.5" htmlFor={`rhr-${date}`}>
            Resting HR (bpm)
          </label>
          <input
            id={`rhr-${date}`}
            type="number"
            inputMode="numeric"
            min={25}
            max={150}
            placeholder="Optional"
            value={rhr}
            onChange={(e) => setRhr(e.target.value)}
            className="w-full rounded bg-gray-800 border border-gray-700 px-2 py-1 text-xs text-gray-100 placeholder-gray-600 focus:outline-none focus:border-gray-500"
          />
          {rhrHint && <p className="text-[10px] text-gray-500 mt-0.5">{rhrHint}</p>}
        </div>
        <div>
          <label className="block text-[11px] text-gray-500 mb-0.5" htmlFor={`hrv-${date}`}>
            HRV (ms)
          </label>
          <input
            id={`hrv-${date}`}
            type="number"
            inputMode="decimal"
            min={1}
            max={300}
            step="0.5"
            placeholder="Optional"
            value={hrv}
            onChange={(e) => setHrv(e.target.value)}
            className="w-full rounded bg-gray-800 border border-gray-700 px-2 py-1 text-xs text-gray-100 placeholder-gray-600 focus:outline-none focus:border-gray-500"
          />
          {hrvHint && <p className="text-[10px] text-gray-500 mt-0.5">{hrvHint}</p>}
        </div>
      </div>

      <div>
        <label className="block text-[11px] text-gray-500 mb-0.5" htmlFor={`rnote-${date}`}>
          Quick note (optional)
        </label>
        <input
          id={`rnote-${date}`}
          type="text"
          maxLength={500}
          placeholder="Heat/humidity, travel, left calf tight, poor sleep…"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          className="w-full rounded bg-gray-800 border border-gray-700 px-2.5 py-1.5 text-xs text-gray-100 placeholder-gray-600 focus:outline-none focus:border-gray-500"
        />
      </div>

      {error && (
        <p role="alert" className="text-xs text-red-400">
          {error}
        </p>
      )}

      <div className="flex items-center gap-2 pt-0.5">
        <Button size="sm" onClick={handleSave} loading={saving} disabled={deleting}>
          {saving ? "Saving…" : "Save check-in"}
        </Button>
        {onCancel && (
          <Button size="sm" variant="ghost" onClick={onCancel} disabled={saving || deleting}>
            Cancel
          </Button>
        )}
        {initial && onDeleted && (
          <button
            type="button"
            onClick={handleDelete}
            disabled={saving || deleting}
            className="ml-auto text-xs text-gray-500 hover:text-red-400 disabled:opacity-40 transition-colors"
          >
            {deleting ? "Clearing…" : "Clear"}
          </button>
        )}
      </div>
    </div>
  );
}
