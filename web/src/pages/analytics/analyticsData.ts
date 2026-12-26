// Pure types and data shaping for the minimal single-page Analytics view.
// Zero React imports so node:test can test this module directly.

import { convert, type UnitSystem } from "../../units";

// ── API payload types ────────────────────────────────────────────────────────

export interface ExcludedRecording {
  activity_id: number;
  date: string;
  name: string;
  sport_type: string;
  raw_moving_time_s: number;
  duration_formatted: string;
  distance_m: number;
  distance_formatted: string;
  reason_code: string;
  reason: string;
}

export interface CoveragePayload {
  covered_through: string | null;
  covered_through_label: string | null;
  today: string;
  is_stale: boolean;
  last_sync_at: string | null;
  excluded_recordings: ExcludedRecording[];
  excluded_hours: number;
}

export interface RaceOption {
  entry_id: number;
  date: string;
  title: string;
  kind: "race" | "event";
  sport: "run" | "ride" | "other";
  distance_m: number | null;
  distance_formatted: string | null;
  elevation_m: number | null;
  elevation_formatted: string | null;
  has_linked_result: boolean;
}

export interface PeakSessionRef {
  activity_id: number;
  date: string;
  name: string;
  value: number;
  formatted: string;
}

export interface PlannedPeakRef {
  entry_id: number;
  date: string;
  workout_type: string;
  distance_m: number;
  distance_formatted: string;
  elevation_m: number | null;
  elevation_formatted: string | null;
}

export interface DemandMetric {
  race_value: number | null;
  race_formatted: string | null;
  done_value: number | null;
  done_formatted: string | null;
  pct: number | null;
  done_session: PeakSessionRef | null;
  missing_reason: string | null;
}

export interface RaceDemand {
  distance: DemandMetric;
  elevation: DemandMetric;
  biggest_planned: PlannedPeakRef | null;
  sentence: string;
}

export interface BuildWeekPoint {
  t_week: number;
  label: string;
  week_start: string;
  status: "covered" | "partial" | "not_synced" | "future" | "no_data";
  actual_hours: number | null;
  planned_hours: number | null;
  baseline_hours: number | null;
}

export interface UnscoredPlannedEntry {
  entry_id: number;
  date: string;
  label: string;
  week_label: string;
}

export interface BuildComparisonSummary {
  baseline_entry_id: number;
  baseline_title: string;
  baseline_date: string;
  span_label: string | null;
  comparable_weeks: number;
  current_avg_hours: number | null;
  baseline_avg_hours: number | null;
  current_longest_pct: number | null;
  baseline_longest_pct: number | null;
  sentence: string;
}

export interface RaceResponse {
  mode: string;
  unit_system: UnitSystem;
  coverage: CoveragePayload;
  as_of: string | null;
  selected_race: RaceOption | null;
  selected_baseline: RaceOption | null;
  race_options: RaceOption[];
  baseline_options: RaceOption[];
  days_to_race: number | null;
  demand: RaceDemand | null;
  weeks: BuildWeekPoint[];
  unscored_planned: UnscoredPlannedEntry[];
  comparison: BuildComparisonSummary | null;
  methodology: string;
}

export interface HistoryWeekPoint {
  week_start: string;
  status: "covered" | "partial" | "not_synced" | "no_data";
  total_hours: number | null;
  easy_hours: number | null;
  moderate_hours: number | null;
  hard_hours: number | null;
  no_hr_hours: number | null;
  ctl_hours_per_week: number | null;
  last_year_hours: number | null;
  climb_m: number | null;
  last_year_climb_m: number | null;
}

export interface HistoryResponse {
  mode: string;
  unit_system: UnitSystem;
  coverage: CoveragePayload;
  as_of: string | null;
  weeks_requested: number;
  has_data: boolean;
  weeks: HistoryWeekPoint[];
  recent_4wk: {
    recent_avg_hours: number | null;
    last_year_avg_hours: number | null;
    delta_pct: number | null;
    sentence: string;
  };
  ytd: {
    year: number | null;
    ytd_hours: number | null;
    last_year_ytd_hours: number | null;
    delta_pct: number | null;
    sentence: string;
  };
  intensity_12wk: {
    easy_pct: number | null;
    moderate_pct: number | null;
    hard_pct: number | null;
    no_hr_pct: number | null;
    indoor_easy_pct: number | null;
    outdoor_easy_pct: number | null;
    sentence: string;
  };
  max_hr_setting: number | null;
  highest_recorded_hr: number | null;
  methodology: string;
}

// ── Pure chart shaping ───────────────────────────────────────────────────────

export interface ShapedHistoryRow {
  weekStart: string;
  status: HistoryWeekPoint["status"];
  easy: number | null;
  moderate: number | null;
  hard: number | null;
  noHr: number | null;
  total: number | null;
  ctl: number | null;
  lastYear: number | null;
  climb: number | null;
  lastYearClimb: number | null;
}

/** Convert HistoryWeekPoint[] into Recharts rows, preserving null gaps for unsynced/empty history. */
export function shapeHistoryWeeks(
  weeks: HistoryWeekPoint[],
  system: UnitSystem,
): ShapedHistoryRow[] {
  return weeks.map((w) => ({
    weekStart: w.week_start,
    status: w.status,
    easy: w.easy_hours,
    moderate: w.moderate_hours,
    hard: w.hard_hours,
    noHr: w.no_hr_hours,
    total: w.total_hours,
    ctl: w.ctl_hours_per_week,
    lastYear: w.last_year_hours,
    climb: w.climb_m != null ? Math.round(convert(w.climb_m, "elevation", system)) : null,
    lastYearClimb:
      w.last_year_climb_m != null ? Math.round(convert(w.last_year_climb_m, "elevation", system)) : null,
  }));
}

export interface ShapedRaceWeekRow {
  label: string;
  weekStart: string;
  status: BuildWeekPoint["status"];
  actual: number | null;
  planned: number | null;
  baseline: number | null;
}

/** Shape BuildWeekPoint[] into Recharts rows, keeping null for unsynced and unplanned weeks. */
export function shapeRaceWeeks(weeks: BuildWeekPoint[]): ShapedRaceWeekRow[] {
  return weeks.map((w) => ({
    label: w.label,
    weekStart: w.week_start,
    status: w.status,
    actual: w.actual_hours,
    planned: w.planned_hours,
    baseline: w.baseline_hours,
  }));
}

/** Build a coach chat draft from a section's question and computed sentence(s). */
export function coachDraft(question: string, summary: string): string {
  return `${question}\n\nFrom Analytics: ${summary}\n\nWhat do you make of this, and what should I focus on next?`;
}
