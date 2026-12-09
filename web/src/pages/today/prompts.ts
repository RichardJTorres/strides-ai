// Pure helpers for the Today dashboard: race countdown selection, load zone, upcoming session
// preview, and context-aware coach prompt starters. Zero runtime imports so node:test can test
// it directly.

import type { Mode } from "../../ui/theme";
import type { ActivityHandoff } from "../chatActivityHandoff";
import type { ComplianceDay, Entry, Race } from "../calendar/types";
import type { WeekStatus } from "../../progress/api";

export interface SelectedRace extends Race {
  daysOut: number;
  weeksOut: number;
  countdown: string;
  isARace: boolean;
}

export interface LoadZone {
  label: string;
  tone: "success" | "danger" | "neutral";
  colorClass: string;
}

export interface RecentActivitySummary {
  id: number;
  name: string | null;
  date: string | null;
  sport_type: string | null;
  deep_dive_report?: string | null;
}

export interface TrainingConflict {
  kind: string;
  date: string;
  detail: string;
  hard: boolean;
}

export interface PromptStarter {
  id: string;
  label: string;
  subtitle: string;
  draft: string;
  attachActivity?: ActivityHandoff;
}

export interface PromptContext {
  mode: Mode;
  todayStr: string;
  todayEntries: Entry[];
  todayCompliance?: Record<number, ComplianceDay>;
  isBlockedToday?: boolean;
  recentActivity: RecentActivitySummary | null;
  nextRace: SelectedRace | null;
  conflicts: TrainingConflict[];
  streakWeekStatus?: WeekStatus | null;
}

const MS_PER_DAY = 86_400_000;

/** Calendar-day difference (`toIso - fromIso`), immune to DST transitions. */
export function daysBetween(fromIso: string, toIso: string): number {
  const a = new Date(`${fromIso}T12:00:00Z`).getTime();
  const b = new Date(`${toIso}T12:00:00Z`).getTime();
  if (Number.isNaN(a) || Number.isNaN(b)) return 0;
  return Math.round((b - a) / MS_PER_DAY);
}

/** Add `days` calendar days to a YYYY-MM-DD string. */
export function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export function formatGreeting(hour: number): string {
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

/** Short label for the countdown card ("Race day", "Tomorrow", "In 5 days", "In 3w 2d"). */
export function formatCountdown(daysOut: number): string {
  if (daysOut <= 0) return "Race day";
  if (daysOut === 1) return "Tomorrow";
  if (daysOut < 14) return `In ${daysOut} days`;
  const weeks = Math.floor(daysOut / 7);
  const rem = daysOut % 7;
  return rem === 0 ? `In ${weeks} weeks` : `In ${weeks}w ${rem}d`;
}

/** Natural prose countdown for a chat prompt ("tomorrow", "in 5 days", "in 6 weeks"). */
export function formatCountdownPhrase(daysOut: number): string {
  if (daysOut <= 0) return "today";
  if (daysOut === 1) return "tomorrow";
  if (daysOut < 14) return `in ${daysOut} days`;
  const weeks = Math.round(daysOut / 7);
  return `in ${weeks} week${weeks === 1 ? "" : "s"}`;
}

/**
 * Pick the race to highlight on Today's status strip:
 * prioritizes the earliest upcoming A-race (`priority === "A"`), otherwise the earliest upcoming
 * race of any priority. Past races (`date < todayStr`) are ignored.
 */
export function selectNextRace(races: Race[] | null | undefined, todayStr: string): SelectedRace | null {
  if (!races || races.length === 0) return null;
  const upcoming = races
    .filter((r) => Boolean(r.date) && r.date >= todayStr)
    .sort((a, b) => a.date.localeCompare(b.date));
  if (upcoming.length === 0) return null;

  const aRace = upcoming.find((r) => (r.priority ?? "").trim().toUpperCase() === "A");
  const chosen = aRace ?? upcoming[0];
  const daysOut = Math.max(0, daysBetween(todayStr, chosen.date));
  return {
    ...chosen,
    daysOut,
    weeksOut: Math.floor(daysOut / 7),
    countdown: formatCountdown(daysOut),
    isARace: (chosen.priority ?? "").trim().toUpperCase() === "A",
  };
}

/** Interpret the ATL/CTL ratio using the backend's shared thresholds. */
export function loadZone(
  ratio: number | null,
  thresholds?: { acwr_low: number; acwr_high: number } | null,
): LoadZone | null {
  if (ratio === null || !thresholds) return null;
  if (ratio > thresholds.acwr_high) {
    return { label: "High fatigue", tone: "danger", colorClass: "text-red-400" };
  }
  if (ratio < thresholds.acwr_low) {
    return { label: "Fresh", tone: "neutral", colorClass: "text-gray-400" };
  }
  return { label: "Optimal", tone: "success", colorClass: "text-green-400" };
}

/** Earliest planned workout, race, or event strictly after `todayStr`, for rest-day / empty previews. */
export function findNextPlannedSession(entries: Entry[], todayStr: string): Entry | null {
  const upcoming = entries
    .filter((e) => e.date > todayStr && (e.kind === "workout" || e.kind === "race" || e.kind === "event"))
    .sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
  return upcoming[0] ?? null;
}

function relativeDayLabel(activityDate: string | null, todayStr: string): string | null {
  if (!activityDate) return null;
  const diff = daysBetween(activityDate, todayStr);
  if (diff === 0) return "today";
  if (diff === 1) return "yesterday";
  if (diff > 1 && diff <= 6) return `${diff} days ago`;
  return activityDate;
}

function toHandoff(a: RecentActivitySummary): ActivityHandoff {
  return {
    id: a.id,
    name: a.name,
    date: a.date,
    sport_type: a.sport_type,
    deep_dive_report: a.deep_dive_report ? "1" : null,
  };
}

function shortenName(name: string | null | undefined, max = 28): string {
  const clean = (name ?? "").trim();
  if (!clean) return "recent session";
  return clean.length > max ? `${clean.slice(0, max - 1).trimEnd()}…` : clean;
}

/**
 * Generate up to 4 context-aware coach prompt starters from live dashboard state.
 * Clicking a starter drafts a message in #chat (never auto-sends) and attaches the relevant
 * activity when applicable.
 */
export function buildPromptStarters(ctx: PromptContext): PromptStarter[] {
  const starters: PromptStarter[] = [];
  const push = (item: PromptStarter) => {
    if (!starters.some((s) => s.id === item.id)) starters.push(item);
  };

  // 1. Recent activity debrief (within 2 days for cardio, 4 days for lifting)
  if (ctx.recentActivity && ctx.recentActivity.date) {
    const ageDays = daysBetween(ctx.recentActivity.date, ctx.todayStr);
    const maxAge = ctx.mode === "lifting" ? 4 : 2;
    if (ageDays >= 0 && ageDays <= maxAge) {
      const when = relativeDayLabel(ctx.recentActivity.date, ctx.todayStr) ?? ctx.recentActivity.date;
      const fullName = ctx.recentActivity.name?.trim() || "session";
      const shortName = shortenName(fullName);
      push({
        id: "debrief-recent",
        label: `Debrief ${shortName}`,
        subtitle: when === "today" ? "From today" : when === "yesterday" ? "From yesterday" : `Logged ${when}`,
        draft: `Debrief my ${fullName} from ${when}. How did it look, and what should I adjust going forward?`,
        attachActivity: toHandoff(ctx.recentActivity),
      });
    }
  }

  // Lifting mode has no calendar/races/CTL — return strength-tailored starters.
  if (ctx.mode === "lifting") {
    push({
      id: "lifting-next",
      label: "Plan my next lifting session",
      subtitle: "Exercises, sets & targets",
      draft: "Based on my recent sessions and volume, what should I focus on in my next lifting workout?",
    });
    push({
      id: "lifting-progression",
      label: "Review volume & strength progress",
      subtitle: "Recent trends & PRs",
      draft: "How are my lifting volume and strength trends progressing over the last few weeks?",
    });
    push({
      id: "lifting-deload",
      label: "Check if I need a deload",
      subtitle: "Fatigue & recovery check",
      draft: "Looking at my recent training volume and effort, should I keep pushing or schedule a deload week?",
    });
    return starters.slice(0, 4);
  }

  // 2. Today's planned race, event, or workout (cardio modes)
  const todayRace = ctx.todayEntries.find((e) => e.kind === "race");
  const todayEvent = ctx.todayEntries.find((e) => e.kind === "event");
  const todayWorkouts = ctx.todayEntries.filter((e) => e.kind === "workout");
  const isEntryDone = (entry: Entry) => {
    const status = ctx.todayCompliance?.[entry.id]?.status;
    return status === "completed" || status === "modified";
  };
  const pendingWorkout = todayWorkouts.find((e) => !isEntryDone(e));

  if (todayRace) {
    const title = todayRace.title?.trim() || todayRace.workout_type || "today's race";
    push({
      id: "today-race",
      label: `Race-day tips for ${shortenName(title, 22)}`,
      subtitle: "Pacing, fueling & cues",
      draft: `I'm racing ${title} today. Any final pacing, fueling, or strategy tips?`,
    });
  } else if (todayEvent) {
    const title = todayEvent.title?.trim() || todayEvent.workout_type || "today's event";
    push({
      id: "today-event",
      label: `Tips for ${shortenName(title, 24)}`,
      subtitle: "Pacing, fueling & approach",
      draft: `I have ${title} today. Any pacing, fueling, or approach cues?`,
    });
  } else if (pendingWorkout) {
    push({
      id: "today-workout",
      label: `Focus for today's ${pendingWorkout.workout_type}`,
      subtitle: "Execution & pacing cues",
      draft: `What should I focus on in today's ${pendingWorkout.workout_type}, and how should I pace it?`,
    });
  } else if (todayWorkouts.length === 0 && !ctx.isBlockedToday) {
    const isRest = ctx.todayEntries.some((e) => e.kind === "rest" || e.kind === "travel");
    if (!isRest) {
      push({
        id: "plan-today",
        label: "What should I do today?",
        subtitle: "Nothing planned on calendar",
        draft: "I don't have a workout planned today. Based on my recent load and upcoming week, should I train or take a rest day?",
      });
    }
  }

  // 3. Upcoming race check
  if (ctx.nextRace && ctx.nextRace.daysOut > 0) {
    const phrase = formatCountdownPhrase(ctx.nextRace.daysOut);
    push({
      id: "race-check",
      label: `On track for ${shortenName(ctx.nextRace.name, 22)}?`,
      subtitle: ctx.nextRace.countdown,
      draft: `Am I on track for ${ctx.nextRace.name} ${phrase} (${ctx.nextRace.date})? What should I prioritize right now?`,
    });
  }

  // 4. Training-state conflict / advisory flag
  if (ctx.conflicts.length > 0) {
    const top = ctx.conflicts.find((c) => c.hard) ?? ctx.conflicts[0];
    if (top.hard) {
      push({
        id: "conflict",
        label: "Resolve schedule conflict",
        subtitle: top.detail,
        draft: `My calendar shows a conflict (${top.detail}). Can you help me rearrange the week cleanly?`,
      });
    } else if (top.kind === "run_spike") {
      push({
        id: "conflict",
        label: "Review long-run spike",
        subtitle: "Advisory injury-risk flag",
        draft: `My calendar flags a single-run duration spike (${top.detail}). Should I trim or split that session?`,
      });
    } else if (top.kind === "ramp_high") {
      push({
        id: "conflict",
        label: "Check weekly load ramp",
        subtitle: "Advisory volume ramp flag",
        draft: `My planned weekly load ramp is flagged (${top.detail}). Should I dial back volume this week?`,
      });
    } else if (top.kind === "no_recovery_week") {
      push({
        id: "conflict",
        label: "Schedule a recovery week",
        subtitle: "3+ loading weeks in a row",
        draft: "I've stacked several loading weeks without a down week. Where should we place a recovery week?",
      });
    }
  }

  // 5. Streak at risk nudge
  if (ctx.streakWeekStatus === "at_risk" && starters.length < 4) {
    push({
      id: "streak-save",
      label: "Protect this week's streak",
      subtitle: "One more miss breaks it",
      draft: "My plan streak is at risk this week. How can we adjust my remaining sessions so I stay consistent?",
    });
  }

  // 6. Always ensure a practical schedule adjustment starter fits
  if (starters.length < 4) {
    push({
      id: "adjust-week",
      label: "Adjust this week's schedule",
      subtitle: "Reschedule or tweak load",
      draft: "Can we review the rest of this week's training schedule and make any needed adjustments?",
    });
  }

  if (starters.length < 3) {
    push({
      id: "weekly-check",
      label: "Check my recent training trends",
      subtitle: "Volume, load & readiness",
      draft: "How is my training trending over the last few weeks, and how does my current fatigue look?",
    });
  }

  return starters.slice(0, 4);
}
