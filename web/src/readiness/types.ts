/** Subjective daily readiness and post-workout RPE types, scales and pure helpers. */

export interface DailyReadiness {
  date: string;
  sleep_quality: number | null;
  soreness: number | null;
  resting_hr: number | null;
  hrv_ms: number | null;
  niggle: boolean;
  illness: boolean;
  notes: string | null;
  updated_at?: string | null;
}

export interface ReadinessPayload {
  sleep_quality: number | null;
  soreness: number | null;
  resting_hr: number | null;
  hrv_ms: number | null;
  niggle: boolean;
  illness: boolean;
  notes: string | null;
}

export interface ReadinessBaselines {
  window_days: number;
  min_samples: number;
  resting_hr_median: number | null;
  resting_hr_count: number;
  hrv_ms_median: number | null;
  hrv_ms_count: number;
}

export interface ReadinessAlert {
  kind: string;
  severity: "warning" | "info";
  date: string;
  text: string;
}

export interface ReadinessDayResponse {
  entry: DailyReadiness | null;
  baselines: ReadinessBaselines;
}

export interface ReadinessListResponse {
  entries: DailyReadiness[];
  baselines: ReadinessBaselines;
  alerts: ReadinessAlert[];
}

export const SLEEP_SCALE = [
  { value: 1, label: "Poor", short: "Poor" },
  { value: 2, label: "Fair", short: "Fair" },
  { value: 3, label: "OK", short: "OK" },
  { value: 4, label: "Good", short: "Good" },
  { value: 5, label: "Great", short: "Great" },
] as const;

export const SORENESS_SCALE = [
  { value: 1, label: "Fresh", short: "Fresh" },
  { value: 2, label: "Mild", short: "Mild" },
  { value: 3, label: "Moderate", short: "Mod" },
  { value: 4, label: "Heavy", short: "Heavy" },
  { value: 5, label: "Very sore", short: "Sore" },
] as const;

export const RPE_SCALE = [
  { value: 1, label: "Very light" },
  { value: 2, label: "Easy" },
  { value: 3, label: "Light" },
  { value: 4, label: "Moderate" },
  { value: 5, label: "Moderate+" },
  { value: 6, label: "Somewhat hard" },
  { value: 7, label: "Hard" },
  { value: 8, label: "Very hard" },
  { value: 9, label: "Near max" },
  { value: 10, label: "Maximal" },
] as const;

export type ChipTone = "green" | "yellow" | "red" | "default";

export interface ReadinessChip {
  key: string;
  text: string;
  tone: ChipTone;
}

/** Local YYYY-MM-DD for a Date (never UTC slice, which drifts across timezones). */
export function localDateIso(d: Date = new Date()): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function rpeLabel(value: number | null | undefined): string {
  if (value == null) return "";
  const hit = RPE_SCALE.find((r) => r.value === Math.round(value));
  return hit ? hit.label : "";
}

export function formatRpe(value: number | null | undefined): string {
  if (value == null) return "—";
  const rounded = Math.round(value * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

export function rpeTone(value: number | null | undefined): ChipTone {
  if (value == null) return "default";
  if (value <= 4) return "green";
  if (value <= 7) return "yellow";
  return "red";
}

export function sleepTone(value: number | null | undefined): ChipTone {
  if (value == null) return "default";
  if (value >= 4) return "green";
  if (value === 3) return "default";
  return "yellow";
}

export function sorenessTone(value: number | null | undefined): ChipTone {
  if (value == null) return "default";
  if (value <= 2) return "green";
  if (value === 3) return "default";
  if (value === 4) return "yellow";
  return "red";
}

/** Short comparison of today's resting HR / HRV against the 28-day median, when available. */
export function rhrDeltaLabel(
  rhr: number | null | undefined,
  baselines?: ReadinessBaselines | null,
): string | null {
  const med = baselines?.resting_hr_median;
  if (rhr == null || med == null) return null;
  const delta = Math.round(rhr - med);
  if (delta === 0) return `at 28d median (${Math.round(med)})`;
  return `${delta > 0 ? "+" : ""}${delta} vs 28d (${Math.round(med)})`;
}

export function hrvDeltaLabel(
  hrv: number | null | undefined,
  baselines?: ReadinessBaselines | null,
): string | null {
  const med = baselines?.hrv_ms_median;
  if (hrv == null || med == null || med <= 0) return null;
  const pct = Math.round(((hrv - med) / med) * 100);
  if (pct === 0) return `at 28d median (${Math.round(med)})`;
  return `${pct > 0 ? "+" : ""}${pct}% vs 28d (${Math.round(med)})`;
}

/** Compact chips summarising one readiness entry for banners and calendar day panels. */
export function readinessSummaryChips(
  entry: DailyReadiness | null | undefined,
  baselines?: ReadinessBaselines | null,
): ReadinessChip[] {
  if (!entry) return [];
  const chips: ReadinessChip[] = [];
  if (entry.illness) {
    chips.push({ key: "illness", text: "Illness", tone: "red" });
  }
  if (entry.niggle) {
    chips.push({ key: "niggle", text: "Niggle", tone: "yellow" });
  }
  if (entry.sleep_quality != null) {
    const lbl = SLEEP_SCALE.find((s) => s.value === entry.sleep_quality)?.short ?? "";
    chips.push({
      key: "sleep",
      text: `Sleep ${entry.sleep_quality}/5${lbl ? ` (${lbl})` : ""}`,
      tone: sleepTone(entry.sleep_quality),
    });
  }
  if (entry.soreness != null) {
    const lbl = SORENESS_SCALE.find((s) => s.value === entry.soreness)?.short ?? "";
    chips.push({
      key: "soreness",
      text: `Legs ${entry.soreness}/5${lbl ? ` (${lbl})` : ""}`,
      tone: sorenessTone(entry.soreness),
    });
  }
  if (entry.resting_hr != null) {
    const med = baselines?.resting_hr_median;
    const elevated = med != null && entry.resting_hr - med >= 5;
    chips.push({
      key: "rhr",
      text: `RHR ${entry.resting_hr}`,
      tone: elevated ? "yellow" : "default",
    });
  }
  if (entry.hrv_ms != null) {
    const med = baselines?.hrv_ms_median;
    const depressed = med != null && med > 0 && (entry.hrv_ms - med) / med <= -0.15;
    chips.push({
      key: "hrv",
      text: `HRV ${Math.round(entry.hrv_ms)} ms`,
      tone: depressed ? "yellow" : "default",
    });
  }
  return chips;
}

export function hasAnyReadinessValue(payload: ReadinessPayload): boolean {
  return (
    payload.sleep_quality !== null ||
    payload.soreness !== null ||
    payload.resting_hr !== null ||
    payload.hrv_ms !== null ||
    payload.niggle ||
    payload.illness ||
    Boolean(payload.notes && payload.notes.trim())
  );
}
