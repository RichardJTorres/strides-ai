import type { Dispatch, MouseEvent, MutableRefObject, SetStateAction } from "react";
import type { DailyReadiness } from "../../readiness/types";

export type EntryKind = "workout" | "race" | "event" | "rest" | "travel" | "other";

/** One thing on the calendar (GET /api/calendar/entries): an entry flattened with its workout,
 *  race or event detail. `workout_type` is the display label ("Easy Run", "Running Race",
 *  "Cycling Event", "Rest", ...). */
export interface Entry {
  id: number;
  date: string;
  kind: EntryKind;
  title?: string | null;
  notes?: string | null;
  workout_type: string;
  /** What the workout is for (workouts) — the old free-text "description". */
  objective?: string | null;
  /** Legacy display text: the objective, race name or notes. */
  description?: string | null;
  distance_km?: number | null;
  elevation_m?: number | null;
  duration_min?: number | null;
  intensity?: string | null;
  nutrition_json?: string | null;
  route_url?: string | null;
  route_analysis_json?: string | null;
  route_analyzed_at?: string | null;
  // Structured (Zwift-style) workout, cycling types only; structure_text is the server's rendering.
  structure?: Record<string, unknown> | null;
  structure_text?: string | null;
  // Races
  sport?: string | null;
  goal_time_s?: number | null;
  goal_text?: string | null;
  priority?: string | null;
  result_activity_id?: number | null;
}
/** The old name, kept so call sites read the same. */
export type Workout = Entry;

export interface RouteAnalysis {
  verdict: string;
  explanation: string;
  suggestion?: string | null;
}

export interface ComplianceDay {
  date: string;
  entry_id: number | null;
  workout_type: string;
  status: "completed" | "modified" | "missed" | "upcoming" | "unscored";
  planned_distance_km: number | null;
  actual_distance_km: number | null;
  matched_activity_id: number | null;
  note: string;
}

export interface Activity {
  id: number;
  name: string;
  date: string;
  distance_m: number;
  moving_time_s: number;
  elevation_gain_m: number | null;
  avg_pace_s_per_km: number | null;
  avg_hr: number | null;
  perceived_exertion?: number | null;
  sport_type: string;
  deep_dive_report?: string | null;
}

export interface NutritionData {
  calories_pre: number;
  calories_during: number;
  calories_post: number;
  hydration_pre_ml: number;
  hydration_during_ml: number;
  hydration_post_ml: number;
  notes: string;
}

export interface RoutePreview {
  name?: string | null;
  distance_m?: number | null;
  elevation_gain_m?: number | null;
}

export interface Race {
  id?: number;
  date: string;
  name: string;
  target_time?: string | null;
  sport?: string | null;
  priority?: string | null;
}

export interface CalendarEvent {
  id?: number;
  date: string;
  name: string;
  sport?: string | null;
  priority?: string | null;
  distance_km?: number | null;
  duration_min?: number | null;
  intensity?: string | null;
}

export interface Prefs {
  blocked_days: string[];
  races: Race[];
  events?: CalendarEvent[];
}

export interface GeneratedWorkout {
  date: string;
  workout_type: string;
  description?: string | null;
  distance_km?: number | null;
  elevation_m?: number | null;
  duration_min?: number | null;
  intensity?: string | null;
  structure?: Record<string, unknown> | null;
  structure_text?: string | null;
}

export interface GeneratePlanResult {
  workouts: GeneratedWorkout[];
  summary: string;
  warnings?: string[];
}

// strides_ai/training_state.py (GET /api/calendar/training-state). Load and volumes are hours of
// moving time (`unit` = "h"); ramp_pct is vs `baseline`, the mean of the last 4 normal weeks with
// off weeks (travel, race taper, a dip) set aside and listed in `set_aside`. Flags are advisory.
export interface TrainingState {
  mode: "running" | "cycling" | "hybrid" | null;  // whose sessions the load counts
  load: { ctl: number | null; atl: number | null; ratio: number | null };
  thresholds: {
    acwr_low: number; acwr_high: number; ramp_elevated: number; ramp_high: number; ramp_min_delta_h: number;
  };
  unit: string;
  weeks: {
    week_start: string;
    volume: number;
    ramp_pct: number | null;
    baseline: number | null;
    set_aside: string[];
    off: boolean;
    off_reason: "race" | "travel" | "low" | "unplanned" | "layoff" | null;  // "layoff": off false, counted
    flags: string[];
  }[];
  typical_week: { median: number; low: number; high: number; weeks: number } | null;
  capacity: {
    proven_week: { volume: number; weeks: { week_start: string; volume: number }[] } | null;
    longest: Record<string, Record<string, { hours: number; date: string } | null>>;
    recent_off_weeks: { week_start: string; volume: number; reason: string }[];
  };
  constraints?: {
    races: Race[];
    events?: CalendarEvent[];
    blocked_days: string[];
    next_race: { name: string; date: string; days_out: number } | null;
  };
  conflicts: { kind: string; date: string; detail: string; hard: boolean }[];
}

export interface GridCell {
  date: Date;
  dateStr: string;
  dayNum: number;
  inCurrentMonth: boolean;
}

export interface WeekSummary {
  cells: GridCell[];
  plannedKm: number;
  actualKm: number;
  completed: number;
  modified: number;
  missed: number;
  upcoming: number;
}

/** Entries by date, each day oldest first. */
export type Plan = Record<string, Entry[]>;
/** Compliance by entry id. */
export type ComplianceById = Record<number, ComplianceDay>;
export type SetPlan = Dispatch<SetStateAction<Plan>>;
export type DateRange = { start: string; end: string };

/** First day of each grid row (the "week_start" setting). Training weeks stay Monday-Sunday. */
export type WeekStart = "monday" | "sunday";

/** Everything a week row and its day cells read from the page. */
export interface GridProps {
  plan: Plan;
  activities: Record<string, Activity[]>;
  compliance: ComplianceById;
  prefs: Prefs;
  readiness: Record<string, DailyReadiness>;
  trainingState: TrainingState | null;
  todayStr: string;
  /** Misses a week the plan streak forgives (from /api/progress); null until loaded. */
  maxMisses: number | null;
  selectedDate: string | null;
  range: DateRange | null;
  /** First hard conflict (blocked day / race day) per date, for the ⚠ badge. */
  conflictByDate: Record<string, string>;
  /** The entry being dragged. */
  dragFrom: number | null;
  dragOver: string | null;
  setDragFrom: (id: number | null) => void;
  setDragOver: (date: string | null) => void;
  movePending: MutableRefObject<boolean>;
  handleDayClick: (e: MouseEvent, date: string) => void;
  /** Open a day, or with `extend` grow the selected range to it (what shift-click does). */
  activateDay: (date: string, extend: boolean) => void;
  moveWorkout: (entryId: number, to: string) => void;
  /** Opens the week breakdown for the week whose first grid cell is `weekStart`. */
  openWeek: (weekStart: string) => void;
}

/** One operation of POST /api/calendar/entries/bulk, which /api/calendar/what-if also takes. */
export type CalendarOp = { op: "create" | "update" | "delete"; id?: number } & Record<string, unknown>;

/** Why the load model ignores a changed entry (`WhatIfChange.reason`). */
export type WhatIfReason = "past" | "beyond_horizon" | "not_in_load" | "no_duration";

export interface WhatIfChange {
  ref: string;
  op: CalendarOp["op"];
  entry_id: number | null;
  date: string;
  day: string;
  label: string;
  hours: number | null;
  scored: boolean;
  counted: boolean;
  reason: WhatIfReason | null;
}

/** A value that differs between the saved plan and the plan with the change; null = unavailable. */
export interface WhatIfMetric {
  id: string;
  label: string;
  before: number | null;
  after: number | null;
  delta: number | null;
  formatted_before: string | null;
  formatted_after: string | null;
  formatted_delta: string | null;
}

export interface WhatIfViolation {
  kind: string;
  date: string;
  detail: string;
  hard: boolean;
}

export interface WhatIfDigest {
  /** False under 28 days of history: the load metrics are then left out, not zero. */
  sufficient: boolean;
  missing: string[];
  changes: WhatIfChange[];
  metrics: WhatIfMetric[];
  violations: { new: WhatIfViolation[]; resolved: WhatIfViolation[] };
}

/** The coach's complete alternative, already accepted by the calendar's rules as a dry run. */
export interface WhatIfSuggestion {
  ops: CalendarOp[];
  changes: WhatIfChange[];
  metrics: WhatIfMetric[];
  warnings: string[];
}

export interface WhatIfCoach {
  verdict: "fine" | "caution" | "bad";
  headline: string;
  reasons: { text: string; metric_ids: string[] }[];
  suggestion: WhatIfSuggestion | null;
  /** Why the coach's alternative was dropped, when it was. */
  suggestion_rejected: string | null;
  model: string;
}

/** POST /api/calendar/what-if. */
export interface WhatIfResult {
  digest: WhatIfDigest;
  coach: WhatIfCoach | null;
  coach_error: string | null;
}
