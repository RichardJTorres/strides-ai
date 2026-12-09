// Pure helpers for changing entries; the components own the fetching.
import type { CalendarOp, Entry, Plan, WhatIfCoach } from "./types";

export const findEntry = (plan: Plan, id: number): Entry | undefined => {
  for (const entries of Object.values(plan)) {
    const hit = entries.find(e => e.id === id);
    if (hit) return hit;
  }
  return undefined;
};

/** The plan with one entry shown on another day (optimistic; the server confirms or the plan is
 *  reloaded). Entries coexist, so nothing on the target day is displaced. */
export function applyMove(plan: Plan, id: number, to: string): Plan {
  const moving = findEntry(plan, id);
  if (!moving || moving.date === to) return plan;
  const next: Plan = {};
  for (const [date, entries] of Object.entries(plan)) {
    const kept = entries.filter(e => e.id !== id);
    if (kept.length) next[date] = kept;
  }
  next[to] = [...(next[to] ?? []), { ...moving, date: to }].sort((a, b) => a.id - b.id);
  return next;
}

/** Dragging an entry is a date-only PATCH: nothing else about it changes. */
export const datePatch = (to: string) => ({ date: to });

/** The message for a failed write: the server's reason when it gave one. */
export async function failureMessage(res: Response | undefined, fallback: string): Promise<string> {
  const detail = res ? (await res.json().catch(() => null))?.detail : null;
  return typeof detail === "string" && detail ? detail : fallback;
}

export type AcceptMode = "replace" | "append";

/** The change set for accepting a generated block, shared by the preview and the commit so they
 *  cannot disagree. Replace removes the existing *workout* entries in the range (never races,
 *  rest days or travel) and adds the new ones in the same atomic request; append only adds. */
export function generationOps(
  generated: { date: string }[],
  plan: Plan,
  range: { start: string; end: string },
  mode: AcceptMode,
) {
  const replaced: Entry[] = mode === "replace"
    ? Object.entries(plan)
        .filter(([date]) => date >= range.start && date <= range.end)
        .flatMap(([, entries]) => entries.filter(e => e.kind === "workout"))
    : [];
  return {
    replaced,
    ops: [
      ...replaced.map(e => ({ op: "delete", id: e.id })),
      ...generated.map(g => ({ op: "create", ...g })),
    ],
  };
}

/** A fresh idempotency key for one accept attempt; resent unchanged when the attempt is retried. */
export const newRequestId = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `req-${Date.now()}-${Math.random().toString(36).slice(2)}`;

// ── Travel blocks ───────────────────────────────────────────────────────────────
// A trip is not a stored object: it is one travel entry per day, written as one change set.

/** Far past any real trip, so a mistyped year is refused instead of writing thousands of days. */
export const MAX_TRAVEL_DAYS = 366;

/** Every date from `start` through `end` ("YYYY-MM-DD", inclusive), or why there are none. */
export function travelDays(start: string, end: string): { days: string[]; error: string | null } {
  const iso = /^\d{4}-\d{2}-\d{2}$/;
  // UTC has no daylight saving, so a day is always the same number of milliseconds.
  const from = Date.parse(`${start}T00:00:00Z`);
  const to = Date.parse(`${end}T00:00:00Z`);
  const refuse = (error: string) => ({ days: [], error });
  if (!iso.test(start) || !iso.test(end) || Number.isNaN(from) || Number.isNaN(to)) {
    return refuse("Enter a valid end date.");
  }
  if (to < from) return refuse("The end date is before the start date.");
  const count = Math.round((to - from) / 86_400_000) + 1;
  if (count > MAX_TRAVEL_DAYS) return refuse(`A travel block can be at most ${MAX_TRAVEL_DAYS} days.`);
  return {
    days: Array.from({ length: count }, (_, i) => new Date(from + i * 86_400_000).toISOString().slice(0, 10)),
    error: null,
  };
}

/** One travel entry per day. A day that already has travel with the same label is skipped, so
 *  re-adding or extending a trip never doubles it; other travel that day (a flight) stays. */
export function travelOps(
  days: string[], details: { title: string; notes: string }, plan: Plan,
): CalendarOp[] {
  const title = details.title.trim() || null;
  const notes = details.notes.trim() || null;
  return days
    .filter(date => !(plan[date] ?? []).some(e => e.kind === "travel" && (e.title || null) === title))
    .map(date => ({ op: "create", kind: "travel", date, title, notes }));
}

/** The travel entries on any of `days`. */
export const travelEntriesOn = (plan: Plan, days: string[]): Entry[] =>
  days.flatMap(date => (plan[date] ?? []).filter(e => e.kind === "travel"));

/** "Japan ×5, Flight": what a removal would take, so its confirmation can name it. */
export function travelSummary(entries: Entry[]): string {
  const counts = new Map<string, number>();
  for (const e of entries) {
    const label = e.title || "no label";
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  return Array.from(counts).map(([label, n]) => (n > 1 ? `${label} ×${n}` : label)).join(", ");
}

export const deleteOps = (entries: Entry[]): CalendarOp[] =>
  entries.map(e => ({ op: "delete", id: e.id }));

/** The blocked-day list with `days` added or removed. */
export function withBlocked(current: string[], days: string[], blocked: boolean): string[] {
  const changed = new Set(days);
  const kept = current.filter(d => !changed.has(d));
  return blocked ? [...kept, ...days] : kept;
}

/** Strict `H:MM:SS` / `MM:SS` -> seconds, else null (mirrors strides_ai.kinds.parse_goal_time). */
export function parseGoalTime(text: string): number | null {
  const m = /^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$/.exec(text.trim());
  if (!m) return null;
  const h = Number(m[1] ?? 0), min = Number(m[2]), sec = Number(m[3]);
  if (sec > 59 || (m[1] !== undefined && min > 59)) return null;
  return h * 3600 + min * 60 + sec;
}

export const formatGoalTime = (seconds: number | null | undefined): string => {
  if (seconds == null) return "";
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = seconds % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
};

export interface EntryForm {
  workout_type: string; title: string; sport: string; goal_time: string; priority: string;
  result_activity_id: string; description: string; distance: string; elevation: string;
  duration_min: string; intensity: string; route_url: string; clear_structure: boolean;
}

export interface BodyContext {
  /** Set when editing an existing entry; its structure is kept unless the athlete clears it. */
  existing: Entry | null;
  kmFromInput: (value: string) => number | null;
  mFromInput: (value: string) => number | null;
  routeCapable: (workoutType: string) => boolean;
  noDistance: (workoutType: string) => boolean;
  keepsStructure: (workoutType: string) => boolean;
}

/** The request body for saving the form. Create sends `kind` and `date`; edit is a PATCH, so a
 *  field that is not sent is left alone (structure, unless the athlete removes it). */
export function buildEntryBody(
  kind: Entry["kind"], date: string, form: EntryForm, ctx: BodyContext,
): Record<string, unknown> {
  const body: Record<string, unknown> = ctx.existing ? {} : { kind, date };
  const notes = form.description.trim() || null;
  if (kind === "workout") {
    const noDistance = ctx.noDistance(form.workout_type);
    const hasStructure = !!ctx.existing?.structure && ctx.keepsStructure(form.workout_type) && !form.clear_structure;
    Object.assign(body, {
      workout_type: form.workout_type,
      objective: notes,
      distance_km: noDistance ? null : ctx.kmFromInput(form.distance),
      elevation_m: noDistance ? null : ctx.mFromInput(form.elevation),
      intensity: form.intensity || null,
      route_url: ctx.routeCapable(form.workout_type) && form.route_url ? form.route_url : null,
    });
    // A structure decides the duration, so it is not sent while one is kept.
    if (!hasStructure) body.duration_min = form.duration_min ? parseInt(form.duration_min) : null;
    if (form.clear_structure || !ctx.keepsStructure(form.workout_type)) body.structure = null;
  } else if (kind === "race") {
    const goal = form.goal_time.trim();
    const seconds = goal ? parseGoalTime(goal) : null;
    Object.assign(body, {
      title: form.title.trim() || "Race",
      sport: form.sport,
      distance_km: ctx.kmFromInput(form.distance),
      elevation_m: ctx.mFromInput(form.elevation),
      goal_time_s: seconds,
      goal_text: goal && seconds === null ? goal : null,
      priority: form.priority || null,
      route_url: form.sport !== "other" && form.route_url ? form.route_url : null,
      notes,
    });
    if (ctx.existing) body.result_activity_id = form.result_activity_id ? Number(form.result_activity_id) : null;
  } else if (kind === "event") {
    Object.assign(body, {
      title: form.title.trim() || "Event",
      sport: form.sport,
      priority: form.priority || null,
      distance_km: ctx.kmFromInput(form.distance),
      elevation_m: ctx.mFromInput(form.elevation),
      duration_min: form.duration_min ? parseInt(form.duration_min) : null,
      intensity: form.intensity || null,
      route_url: form.sport !== "other" && form.route_url ? form.route_url : null,
      notes,
    });
  } else if (kind === "travel" || kind === "other") {
    Object.assign(body, { title: form.title.trim() || null, notes });
  } else {
    Object.assign(body, { notes });
  }
  return body;
}

/** What a "What if" evaluates for the form: a create for a new entry, an update for an edit.
 *  `body` is `buildEntryBody`'s, so a create already carries `kind` and `date` and an update is a
 *  patch; they are the same operations Save would send, so the preview and the write agree. */
export function whatIfOps(existing: Entry | null, body: Record<string, unknown>): CalendarOp[] {
  return existing ? [{ op: "update", id: existing.id, ...body }] : [{ op: "create", ...body }];
}

/** The operations Apply sends: the athlete's own, or the coach's complete alternative, which
 *  replaces them (it already contains their change, adjusted). */
export function chosenOps(
  mine: CalendarOp[], coach: WhatIfCoach | null | undefined, who: "mine" | "coach",
): CalendarOp[] {
  return who === "coach" ? coach?.suggestion?.ops ?? [] : mine;
}

/** A result is only valid for the operations it was computed from: compare them by this key. */
export const opsKey = (ops: CalendarOp[]): string => JSON.stringify(ops);
