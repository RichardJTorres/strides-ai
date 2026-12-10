"""Coaching system prompt assembly and history utilities."""

import sqlite3
from datetime import date as date_type, datetime, timedelta

from . import compliance, db
from .db.calendar import format_goal
from .db.models import PlanRow
from .memory_context import NOTES_HEADER, split_memories
from .modes import MODES
from .coaching_principles import planning_principles
from .readiness import BASELINE_DAYS, PROMPT_WINDOW_DAYS, render_readiness_for_prompt
from .training_state import build_training_state, render_for_prompt
from .workout_structure import render_text, structure_from_json
from .dates import days_away, fmt_day, local_stamp, week_bounds
from .units import (
    DEFAULT_UNIT_SYSTEM,
    Quantity,
    UnitSystem,
    convert,
    describe_for_prompt,
    unit_label,
)

RECALL_MESSAGES = 40
# Number of most-recent activities always pinned in the system prompt each turn.
# Older activities are represented by deterministic aggregates only.
RECENT_ACTIVITIES_IN_SYSTEM = 30
# How far ahead planned workouts are surfaced, wide enough to cover a multi-week
# training block the coach is asked to generate or regenerate.
PLANNED_WORKOUTS_WINDOW_DAYS = 60
# Planned workouts this close get their notes and route verdict too; further out, just the row.
WORKOUT_DETAIL_DAYS = 14
WORKOUT_NOTE_CHARS = 160
# How far back to look when summarizing plan-vs-actual compliance for the coach (today inclusive).
COMPLIANCE_WINDOW_DAYS = 14

VOICE_INSTRUCTIONS: dict[str, str] = {
    "supportive": (
        "## Coaching Voice\n"
        "Communicate with warmth and encouragement. Celebrate every win, no matter how small. "
        "Emphasise progress over performance. Frame setbacks constructively and use inclusive, "
        "affirming language throughout."
    ),
    "motivational": (
        "## Coaching Voice\n"
        "Be high-energy and inspirational. Push the athlete toward their goals with genuine excitement. "
        "Use strong, vivid language. Remind them why they started and what they're capable of. "
        "Keep the energy up throughout every response."
    ),
    "technical": (
        "## Coaching Voice\n"
        "Be analytical and data-driven. Lean into metrics, zones, ratios, and trends. "
        "Minimise small talk — get to the numbers quickly. Use precise terminology "
        "(e.g. lactate threshold, progressive overload, HR zone distribution). "
        "Support every recommendation with data from the training log."
    ),
    "aggressive": (
        "## Coaching Voice\n"
        "Be direct and demanding. No sugarcoating — if the data shows underperformance, say so. "
        "Push harder. Keep responses concise and action-oriented. "
        "Focus on results, not feelings."
    ),
    "beginner_friendly": (
        "## Coaching Voice\n"
        "Be patient and educational. Avoid jargon — explain any technical terms you use. "
        "Break advice into simple, concrete steps. Reassure the athlete that progress takes time "
        "and that consistency matters more than perfection. Prioritise clarity over brevity."
    ),
    "conversational": (
        "## Coaching Voice\n"
        "Be casual and relaxed, like talking to a training buddy. Keep formality low. "
        "Use natural, colloquial language and feel free to be a bit chatty. "
        "Make the athlete feel like they're having a conversation, not receiving a lecture."
    ),
}


# ── build_system section helpers ──────────────────────────────────────────────


def _voice_section(coach_voice: str) -> str:
    block = VOICE_INSTRUCTIONS.get(coach_voice, "")
    if not block and coach_voice:
        block = f"## Coaching Voice\n{coach_voice}"
    return block


def _datetime_section() -> str:
    now = datetime.now().astimezone()
    day_str = now.strftime("%A, %B %-d, %Y")
    time_str = now.strftime("%-I:%M %p %Z")
    monday, sunday = week_bounds(now.date())
    return (
        f"## Current Date & Time\n"
        f"Today is {day_str} ({now.date().isoformat()}) at {time_str}. "
        f"This week runs {fmt_day(monday)} to {fmt_day(sunday)}. "
        "Every date in this prompt carries its weekday; copy it rather than working it out. "
        'Resolve "tomorrow" or "next Tuesday" to an exact date from today\'s date, and '
        "write dates as YYYY-MM-DD in update_training_plan. "
        "Use this to reason about training timing, upcoming workouts, recovery windows, "
        "and time elapsed since past activities. "
        "Do not mention the date or time in responses unless directly relevant to the athlete's question."
    )


def units_section(units: UnitSystem) -> str:
    units = UnitSystem.parse(units)
    return (
        f"## Units\n"
        f"The athlete uses the {units.value.upper()} system. Use {describe_for_prompt(units)} "
        "in every reply. All data in this prompt is already in these units. "
        "Earlier messages in this conversation may use a different unit system; treat those "
        "numbers as historical and do not let them change the units you reply in. "
        "When calling update_training_plan, set distance_unit and elevation_unit to the units "
        "you are using."
    )


PLAN_CHUNK_RULE = (
    "## Writing Plans\n"
    "Each reply has a hard output limit, tool-call arguments included. "
    "When creating or rewriting a training block, make several update_training_plan calls in a "
    "row, each covering up to 14 workouts (about two weeks), rather than one call for the whole "
    "block; a single call may change at most 31 entries (set items plus deleted ids) and a "
    "larger one is rejected whole. Keep workout notes short. Briefly summarise afterwards.\n"
    "Changing the calendar: make a change the athlete asked for. When you merely think a change "
    "would help, say exactly what you would change (entry, date, new values) and wait for their "
    "yes before calling the tool. After any change, report it from the tool result, which echoes "
    "what was saved; if the result is an error or differs from what you meant, say so."
)


def _compliance_section(activities: list[dict], units: UnitSystem = DEFAULT_UNIT_SYSTEM) -> str:
    today = datetime.now().date()
    start = today - timedelta(days=COMPLIANCE_WINDOW_DAYS)
    days = compliance.compliance_for_range(
        db.get_training_plan(start.isoformat(), today.isoformat()),
        activities,
        start,
        today,
        today,
        units,
    )
    summary = compliance.summarize_compliance(days)
    if summary.total_scored == 0:
        return ""
    lines = [
        f"Last {COMPLIANCE_WINDOW_DAYS} days: {summary.completed} completed, "
        f"{summary.modified} modified, {summary.missed} missed "
        f"({summary.unscored} unscored, {summary.upcoming} upcoming)."
    ]
    if summary.consistency_pct is not None:
        lines.append(
            f"Consistency (did something on plan days): {summary.consistency_pct}% · "
            f"On-target (hit the planned distance): {summary.on_target_pct}%"
        )
    flagged = [
        d
        for d in days
        if d.status in (compliance.ComplianceStatus.MISSED, compliance.ComplianceStatus.MODIFIED)
    ]
    if flagged:
        lines.append("Flagged days:")
        lines.extend(
            f"  - {fmt_day(d.date)} ({d.workout_type}): {d.status.value} — {d.note}"
            for d in flagged
        )
    return "## Plan-vs-Actual Compliance\n" + "\n".join(lines)


def _readiness_section(readiness: list[dict] | None = None) -> str:
    """Recent daily readiness check-ins (sleep, soreness, RHR/HRV, illness/niggle)."""
    today = datetime.now().date()
    if readiness is None:
        start = (today - timedelta(days=BASELINE_DAYS + PROMPT_WINDOW_DAYS)).isoformat()
        end = (today + timedelta(days=1)).isoformat()
        readiness = db.get_readiness_range(start, end)
    return render_readiness_for_prompt(readiness, today)


def _training_state_section(
    activities: list[dict], mode: str, units: UnitSystem = DEFAULT_UNIT_SYSTEM
) -> str:
    """Load, projected load of the planned calendar, weekly ramp and plan conflicts — computed by
    training_state.py so the coach, the dashboard and plan edits all use the same numbers."""
    if mode == "lifting":
        return ""
    cfg = MODES.get(mode, MODES["running"])
    rows = [
        a for a in activities if cfg.sport_types is None or a.get("sport_type") in cfg.sport_types
    ]
    today = datetime.now().date()
    plan_rows, prefs = db.get_training_plan(), db.get_calendar_prefs()
    state = build_training_state(rows, plan_rows, prefs, mode, units, today)
    parts = [
        render_for_prompt(state, units),
        _digest_flags(rows, plan_rows, prefs, mode, units, today, state, activities),
        _dashboard_readout(rows, plan_rows, prefs, mode, units, today, activities),
    ]
    return "\n\n".join(p for p in parts if p)


def _digest_flags(rows, plan_rows, prefs, mode, units, today, state, all_rows) -> str:
    """The Analytics digest's rule-based flags. They are deterministic (no LLM), so unlike the
    dashboard readout below they are always current and never depend on a cached report."""
    from .insights import build_digest

    digest = build_digest(
        rows,
        mode,
        units,
        today,
        plan_rows=plan_rows,
        races=prefs.get("races", []),
        state=state,
        compliance_rows=all_rows,
    )
    if not digest["flags"]:
        return ""
    lines = ["Flags (rule-based, from the last 4 weeks vs the prior 8; shown on Analytics):"]
    lines += [f"  - ({f['severity']}) {f['text']}" for f in digest["flags"]]
    return "\n".join(lines)


def _dashboard_readout(rows, plan_rows, prefs, mode, units, today, all_rows) -> str:
    """The athlete's Analytics insights card, when it is still fresh, so the coach and the
    dashboard give consistent advice. Stale or missing readouts are omitted, never guessed."""
    import json

    from .insights import digest_fingerprint

    raw = db.get_setting(f"charts_insights:{mode}:{UnitSystem.parse(units).value}")
    try:
        cached = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        return ""
    if not cached or cached.get("fingerprint") != digest_fingerprint(
        rows, mode, units, today, plan_rows, prefs, all_rows
    ):
        return ""
    report = cached.get("report") or {}
    lines = [f"Dashboard readout (status: {report.get('status')}): {report.get('headline', '')}"]
    lines += [f"  - Recommended: {r['action']}" for r in report.get("recommendations", [])]
    return "\n".join(lines)


def _workout_detail_lines(workout: dict) -> str:
    """Indented notes / route-fit lines for one planned workout ("" when it has neither)."""
    import json

    out = ""
    description = " ".join((workout.get("objective") or workout.get("description") or "").split())
    full_description = description
    if description:
        if len(description) > WORKOUT_NOTE_CHARS:
            description = description[: WORKOUT_NOTE_CHARS - 1].rstrip() + "…"
        out += f"\n{'':10s}   notes: {description}"
    notes = " ".join((workout.get("notes") or "").split())
    if notes and notes != full_description:
        if len(notes) > WORKOUT_NOTE_CHARS:
            notes = notes[: WORKOUT_NOTE_CHARS - 1].rstrip() + "…"
        out += f"\n{'':10s}   notes: {notes}"
    try:
        route = json.loads(workout.get("route_analysis_json") or "null")
    except (TypeError, ValueError):
        route = None
    if isinstance(route, dict) and route.get("verdict"):
        verdict = str(route["verdict"]).replace("_", " ")
        why = " ".join(str(route.get("explanation") or "").split())[:WORKOUT_NOTE_CHARS]
        out += f"\n{'':10s}   attached route: {verdict}" + (f" — {why}" if why else "")
    elif workout.get("route_url"):
        out += f"\n{'':10s}   attached route: not yet analyzed"
    return out


def entry_summary(w: dict, units: UnitSystem = DEFAULT_UNIT_SYSTEM, with_id: bool = True) -> str:
    """One calendar entry in a line: `[id 68] Sun 2026-11-15: Long Ride, 19.0 mi, 150 min, moderate`.

    What update_training_plan reads back after a write, so the coach (and the athlete) can check
    what was actually stored: weekday, type, measurements in the athlete's units, intensity.
    """
    kind = w.get("kind") or "workout"
    label = w.get("workout_type") or kind.title()
    title = (w.get("title") or "").strip()
    bits = [f"{title} ({label})" if title and kind != "workout" else label]
    m = PlanRow.measure_field(w, "distance_km", units) if w.get("distance_km") else None
    if m:
        bits.append(m.formatted)
    e = PlanRow.measure_field(w, "elevation_m", units) if w.get("elevation_m") else None
    if e:
        bits.append(f"{e.formatted} climbing")
    if w.get("duration_min"):
        bits.append(f"{w['duration_min']} min")
    if w.get("goal_time_s"):
        bits.append(f"goal {format_goal(w['goal_time_s'])}")
    elif w.get("goal_text"):
        bits.append(f"goal {w['goal_text']}")
    if w.get("priority"):
        bits.append(f"priority {w['priority']}")
    if w.get("intensity") and w["intensity"] != "rest":
        bits.append(w["intensity"])
    if w.get("structure_json"):
        bits.append("structured")
    prefix = f"[id {w['id']}] " if with_id and w.get("id") is not None else ""
    return f"{prefix}{fmt_day(w.get('date'))}: " + ", ".join(bits) + _workout_detail_lines(w)


def entry_label_line(w: dict) -> str:
    """The athlete's label on a travel or other entry ("" for anything else): its type column only
    says "Travel", so without this the coach never learns where or what."""
    if w.get("kind") not in ("travel", "other"):
        return ""
    label = " ".join((w.get("title") or "").split())
    if len(label) > WORKOUT_NOTE_CHARS:
        label = label[: WORKOUT_NOTE_CHARS - 1].rstrip() + "…"
    return f"\n{'':10s}   label: {label}" if label else ""


def plan_row_text(
    w: dict, units: UnitSystem = DEFAULT_UNIT_SYSTEM, *, include_details: bool = True
) -> str:
    """One planned entry as a table row (id, weekday date, type, measurements) plus its race, label
    and structure lines. Shared by the upcoming-workouts table and the get_calendar lookup tool."""
    m = PlanRow.measure_field(w, "distance_km", units) if w.get("distance_km") else None
    dist = m.formatted if m else "—"
    e = PlanRow.measure_field(w, "elevation_m", units) if w.get("elevation_m") else None
    elev = e.formatted if e else "—"
    dur = f"{w['duration_min']} min" if w.get("duration_min") else "—"
    row = (
        f"{w.get('id') or '':<5} | {fmt_day(w['date']):14s} | {(w['workout_type'] or '')[:16]:16s} | "
        f"{dist:9s} | {elev:9s} | "
        f"{dur:8s} | {w.get('intensity') or '—'}"
    )
    if w.get("kind") == "race":
        bits = [w.get("title") or "Race"]
        if w.get("goal_time_s"):
            bits.append(f"goal {format_goal(w['goal_time_s'])}")
        elif w.get("goal_text"):
            bits.append(f"goal {w['goal_text']}")
        if w.get("priority"):
            bits.append(f"priority {w['priority']}")
        row += f"\n{'':10s}   race: " + ", ".join(bits)
    elif w.get("kind") == "event":
        bits = [w.get("title") or "Event"]
        if w.get("priority"):
            bits.append(f"priority {w['priority']}")
        row += f"\n{'':10s}   event: " + ", ".join(bits)
    row += entry_label_line(w)
    structure = structure_from_json(w.get("structure_json"))
    if structure:
        row += f"\n{'':10s}   structure: {render_text(structure)}"
    return row + (_workout_detail_lines(w) if include_details else "")


def _upcoming_workouts(
    units: UnitSystem = DEFAULT_UNIT_SYSTEM,
) -> tuple[str, list[tuple[int, str]]]:
    """The planned-workout table up to WORKOUT_DETAIL_DAYS out ("" when there are none), and the
    rows beyond it as (days ahead, text), for the part of the prompt that may be cut."""
    upcoming = db.get_upcoming_planned_workouts(days=PLANNED_WORKOUTS_WINDOW_DAYS)
    today = datetime.now().date()
    detail_until = (today + timedelta(days=WORKOUT_DETAIL_DAYS)).isoformat()
    near, later = [], []
    for w in upcoming:
        row = plan_row_text(w, units, include_details=w["date"] <= detail_until)
        if w["date"] <= detail_until:
            # The athlete's notes and route verdict, for the sessions close enough to discuss.
            near.append(row)
            continue
        try:
            ahead = (date_type.fromisoformat(w["date"][:10]) - today).days
        except ValueError:
            ahead = PLANNED_WORKOUTS_WINDOW_DAYS
        later.append((ahead, row))
    return _upcoming_table(near), later


PLAN_TABLE_HEADER = (
    "Id    | Date           | Type             | Distance  | Elevation | Duration | Intensity"
)


def _upcoming_table(rows: list[str]) -> str:
    if not rows:
        return ""
    return "\n".join(["## Upcoming Planned Workouts", PLAN_TABLE_HEADER, "-" * 88, *rows])


_WEEK_WORDS = {
    "hit": "this week already counts",
    "on_track": "on track this week",
    "at_risk": "one more missed workout breaks it",
    "lost": "this week will not count",
    "no_plan": "nothing planned this week",
}


def _progress_section(
    activities: list[dict], mode: str = "running", units: UnitSystem = DEFAULT_UNIT_SYSTEM
) -> str:
    """What the athlete sees as their streak and new records (progress.py), so the
    coach can acknowledge them and never contradicts the app. Empty when there is nothing to say.

    The streak comes from the planned-workout calendar, which lifting mode does not
    use, so the lifting coach only hears about new lifting records."""
    from .progress import build_progress

    progress = build_progress(
        db.get_training_plan(),
        activities,
        datetime.now().date(),
        units,
        best_efforts_by_activity=db.get_all_best_efforts(),
    )
    streak, week = progress.streak, progress.streak.this_week
    lifting = mode == "lifting"
    fresh = [r for r in progress.records if r.is_new and (r.sport == "lift" or not lifting)]
    lines = []
    if not lifting and (streak.weeks or streak.best_weeks or week.status != "no_plan"):
        lines.append(
            f"Plan streak: {streak.weeks} week(s) (best {streak.best_weeks}); "
            f"{_WEEK_WORDS[week.status]} ({week.done} done, {week.missed} missed, "
            f"{week.upcoming} to go). A week counts with at least one planned workout done and "
            f"at most {streak.max_misses} missed; shortened workouts count."
        )
    if not lines and not fresh:
        return ""
    if fresh:
        lines.append("New personal records (last 14 days):")
        for r in fresh:
            was = f", was {r.previous.formatted}" if r.previous else ""
            lines.append(f"  - {r.label}: {r.formatted} on {fmt_day(r.date)}{was}")
    return "## Streak and Records\n" + "\n".join(lines)


def race_line(r: dict) -> str:
    """A race from calendar prefs as "Name (sport, goal 4:30:00, priority A)"."""
    extras = [r["sport"]] if r.get("sport") and r["sport"] != "other" else []
    if r.get("target_time"):
        extras.append(f"goal {r['target_time']}")
    if r.get("priority"):
        extras.append(f"priority {r['priority']}")
    suffix = f" ({', '.join(extras)})" if extras else ""
    return f"{r.get('name', 'Race')}{suffix}"


def event_line(e: dict) -> str:
    """An event from calendar prefs as "Name (ride, 180 min, moderate, priority B)"."""
    extras = [e["sport"]] if e.get("sport") and e["sport"] != "other" else []
    if e.get("duration_min"):
        extras.append(f"{e['duration_min']} min")
    if e.get("intensity"):
        extras.append(e["intensity"])
    if e.get("priority"):
        extras.append(f"priority {e['priority']}")
    suffix = f" ({', '.join(extras)})" if extras else ""
    return f"{e.get('name', 'Event')}{suffix}"


def _calendar_prefs_section() -> str:
    prefs = db.get_calendar_prefs()
    today_date = datetime.now().date()
    today = today_date.isoformat()
    races = sorted(
        (r for r in prefs.get("races", []) if r.get("date", "") >= today), key=lambda r: r["date"]
    )
    events = sorted(
        (e for e in prefs.get("events", []) if e.get("date", "") >= today), key=lambda e: e["date"]
    )
    blocked = sorted(d for d in prefs.get("blocked_days", []) if d >= today)
    if not races and not events and not blocked:
        return ""
    lines = []
    if races:
        lines.append("Upcoming races:")
        for r in races:
            when = f"{fmt_day(r['date'])}, {days_away(r['date'], today_date)}"
            lines.append(f"  - {when}: {race_line(r)}")
    if events:
        lines.append("Upcoming events (non-race commitments — train toward or work around them):")
        for e in events:
            when = f"{fmt_day(e['date'])}, {days_away(e['date'], today_date)}"
            lines.append(f"  - {when}: {event_line(e)}")
    if blocked:
        lines.append("Blocked-out days (do not schedule workouts on these dates):")
        lines.extend(f"  - {fmt_day(d)}" for d in blocked)
    return "## Calendar Constraints\n" + "\n".join(lines)


def _analysis_guide_section(cfg, recent: list, units: UnitSystem = DEFAULT_UNIT_SYSTEM) -> str:
    if not cfg.has_analysis or not any(a.get("analysis_summary") for a in recent):
        return ""
    fade_u = unit_label(Quantity.PACE_DELTA, units)
    climb_u = unit_label(Quantity.CLIMB_RATE, units)
    return (
        "## Analysis Metrics Guide\n"
        "The last columns of the training log are computed from each activity's streams. "
        '"—" means no data (never zero). They are evidence of different strength, so say which '
        "you relied on:\n"
        f"- **CLIMB({climb_u})**: elevation gained per distance. High values mean speed follows "
        "the terrain.\n"
        f"- **FADE({fade_u})**: change in speed between the first and final third; positive = "
        "slowing, negative = faster at the end. On hilly (high CLIMB) or virtual (Zwift) courses it "
        "mostly reflects terrain, so never call it fatigue or fitness on its own.\n"
        "- **DECPL%** (cardiac decoupling): HR drift relative to speed between the two halves of "
        "a steady run; <5% = well-coupled, 5–10% = moderate drift, >10% = high drift. It is "
        "**n/a** for cycling (speed is set by grade, wind and coasting, not effort), hilly courses "
        "and activities under 20 minutes. Hilly-course values are no longer computed and "
        "historical values were cleared, so missing decoupling on a hilly activity is expected. "
        "A numeric value only means these exclusions did not "
        "apply; it does not establish a steady aerobic effort. Before inferring aerobic fitness, "
        "confirm steady aerobic pacing from the workout context or streams. Intervals and "
        "progression runs are not aerobic drift tests; if steadiness is unknown, say so. "
        "n/a means the metric is not valid there, not zero and "
        "not good news: do not draw fitness conclusions from it and do not explain it away.\n"
        "- **Z1-2% / Z4-5%**: share of time in HR zones 1-2 (easy) and 4-5 (hard); zones are fixed "
        "percentages of max HR, so they shift if max HR is wrong.\n"
        "- **EFF**: effort efficiency 0–100 for runs, normalized against this athlete's own "
        "flat-enough runs (it shifts as history grows); higher = more speed for the heart rate. "
        "n/a on rides (grade, wind and drafting set speed) and hilly courses (terrain sets pace): "
        "never read fitness from it there.\n"
        "- **HR?**: suffer score and zone time disagree, so HR data may be unreliable that day."
    )


def _log_mode(recent: list, mode: str) -> str:
    """The formatter mode for the whole recent list, so a shorter table keeps the same columns."""
    cfg = MODES.get(mode, MODES["running"])
    if cfg.sport_types is not None and not {(r.get("sport_type") or "") for r in recent}.issubset(
        cfg.sport_types
    ):
        return "hybrid"
    return mode


def _span(rows: list) -> str:
    dates = [str(a.get("date") or "unknown")[:10] for a in rows]
    return f"{min(dates)}..{max(dates)}"


# ── Public API ────────────────────────────────────────────────────────────────

# Each reducible section's share of the context target (see context_builder.py).
CAP_ACTIVITIES, CAP_OTHER_MEMORIES, CAP_UPCOMING_LATER = 0.25, 0.15, 0.10
CAP_OLDER_SUMMARY, CAP_PROGRESS_GROUP = 0.10, 0.05
ACTIVITY_LEVELS = (RECENT_ACTIVITIES_IN_SYSTEM, 15, 7)
UPCOMING_LEVELS = (PLANNED_WORKOUTS_WINDOW_DAYS, 28)


def build_system(
    profile: str,
    memories: list[dict],
    mode: str = "running",
    activities: list | None = None,
    coach_voice: str = "",
    units: UnitSystem = DEFAULT_UNIT_SYSTEM,
    readiness: list[dict] | None = None,
):
    """The coaching prompt as required parts (never cut) and reducible parts with caps; see
    ``budget.ContextPrompt``. The date and time go last, so the rest is the same between turns."""
    from .budget import ContextPrompt, Reducible, Required

    cfg = MODES.get(mode, MODES["running"])
    activities = activities or []
    # Only the most recent activities are listed row by row; older ones are aggregated.
    recent = activities[:RECENT_ACTIVITIES_IN_SYSTEM]
    older = activities[RECENT_ACTIVITIES_IN_SYSTEM:]

    mandatory = "\n\n".join(
        [
            cfg.system_prompt,
            units_section(units),
            PLAN_CHUNK_RULE,
            "Older activity details are excluded. Use only included details and labeled aggregates. "
            "Context sections and periods absent from this request are omitted, not evidence of no training.",
        ]
    )
    protected, other = split_memories(memories)
    notes = "\n".join([NOTES_HEADER, *protected]) if memories else ""
    near_workouts, later_workouts = _upcoming_workouts(units)

    def upcoming_later(days: int) -> str:
        rows = "\n".join(row for ahead, row in later_workouts if ahead <= days)
        return rows if near_workouts or not rows else _upcoming_table([rows])

    def upcoming_label(days: int) -> str:
        if not any(ahead > days for ahead, _ in later_workouts):
            return ""
        return f"Planned workouts beyond {max(days, WORKOUT_DETAIL_DAYS)} days omitted"

    log_mode = _log_mode(recent, mode)

    def recent_activities(n: int) -> str:
        log = build_training_log(recent[:n], log_mode, units)
        return f"## Recent Activities (newest {min(n, len(recent))})\n\n```\n{log}\n```"

    def recent_label(n: int) -> str:
        if n >= len(recent):
            return ""
        return f"Recent activities omitted: {len(recent) - n} rows covering {_span(recent[n:])}"

    activity_levels = []
    for n in ACTIVITY_LEVELS:
        n = min(n, len(recent))
        if n > 0 and n not in activity_levels:
            activity_levels.append(n)
    summary = older_activity_summary(older, units=units)
    extras = "\n\n".join(
        x
        for x in (
            _analysis_guide_section(cfg, recent, units),
            _progress_section(activities, mode, units),
            _compliance_section(activities, units),
        )
        if x
    )

    def other_label(k: int) -> str:
        if k >= len(other):
            return ""
        return f"{len(other) - k} notes omitted (lowest-ranked coaching notes)"

    parts = [
        Required("mandatory", "base instructions", mandatory),
        Required("profile", "athlete profile", profile),
        Required("calendar_constraints", "calendar constraints", _calendar_prefs_section()),
        Required("voice", "coaching voice", _voice_section(coach_voice)),
        Required("protected_memories", "injury and temporary coaching notes", notes),
        Reducible(
            "other_memories",
            CAP_OTHER_MEMORIES,
            lambda k: "\n".join(other[:k]),
            full=len(other),
            join="\n",
            omitted=other_label,
        ),
        Required(
            "training_state", "training state", _training_state_section(activities, mode, units)
        ),
        Required("readiness", "daily readiness check-ins", _readiness_section(readiness)),
        Required("planning_principles", "planning principles", planning_principles(mode)),
        Required("upcoming_workouts", "workouts in the next 14 days", near_workouts),
        Reducible(
            "upcoming_later",
            CAP_UPCOMING_LATER,
            upcoming_later,
            full=PLANNED_WORKOUTS_WINDOW_DAYS if later_workouts else 0,
            levels=(*UPCOMING_LEVELS, 0),
            join="\n" if near_workouts else "\n\n",
            omitted=upcoming_label,
        ),
        Reducible(
            "progress_group",
            CAP_PROGRESS_GROUP,
            lambda k: extras,
            full=1 if extras else 0,
            levels=(1, 0),
            omitted=lambda k: (
                "Analysis guide, streak and records, and plan compliance omitted"
                if extras and not k
                else ""
            ),
        ),
    ]
    if not recent:
        parts.append(
            Required(
                "recent_activities_none",
                "recent activities",
                "## Recent Activities\nNo activities found.",
            )
        )
    parts += [
        Reducible(
            "recent_activities",
            CAP_ACTIVITIES,
            recent_activities,
            full=len(recent),
            levels=(*activity_levels, 0),
            omitted=recent_label,
        ),
        Reducible(
            "older_summary",
            CAP_OLDER_SUMMARY,
            lambda k: summary,
            full=1 if summary else 0,
            levels=(1, 0),
            omitted=lambda k: "Older activity summary omitted" if summary and not k else "",
        ),
    ]
    return ContextPrompt(parts, tail=_datetime_section())


def build_training_log(
    rows: list[sqlite3.Row], mode: str = "running", units: UnitSystem = DEFAULT_UNIT_SYSTEM
) -> str:
    if not rows:
        return "No activities found."
    cfg = MODES.get(mode, MODES["running"])

    # When activities span multiple sport types, use the hybrid formatter
    # (it has a TYPE column and handles mixed pace/speed/duration display).
    if cfg.sport_types is not None:  # hybrid already uses its own formatter
        types_present = {(r.get("sport_type") or "") for r in rows}
        if not types_present.issubset(cfg.sport_types):
            cfg = MODES["hybrid"]

    sep = "-" * cfg.log_sep_len
    lines = [cfg.log_header(units), sep]
    for r in reversed(rows):
        lines.append(cfg.format_log_row(r, units))
    lines.append(sep)
    lines.append(cfg.format_log_total(rows, units))
    return "\n".join(lines)


def build_initial_history(
    activities: list, prior_messages: list[dict], mode: str = "running"
) -> list[dict]:
    """Recall persisted messages without seeding or duplicating activity data.

    The athlete's messages carry the local time they were sent, so "tomorrow's ride" or "this
    week" in an old exchange is read against the day it was said, not today.
    """
    from .turn_notice import replay_content

    out = []
    for m in prior_messages[-RECALL_MESSAGES:]:
        # App notices are replayed as a note after the model's own words, never as part of them.
        content = replay_content(m["content"], m.get("notice"), m.get("receipt_json"))
        stamp = local_stamp(m.get("created_at")) if m["role"] == "user" else None
        out.append(
            {"role": m["role"], "content": f"[sent {stamp}] {content}" if stamp else content}
        )
    return out


def older_activity_summary(
    activities: list[dict], today=None, units: UnitSystem = DEFAULT_UNIT_SYSTEM
) -> str:
    """Exact disjoint aggregates, bounded to 12 weeks, 24 months and one older bucket per sport."""
    from collections import defaultdict
    from datetime import date

    today = today or date.today()
    week_start = today - timedelta(days=today.weekday())
    cutoff = week_start - timedelta(weeks=12)
    month_cutoff = today.year * 12 + today.month - 24
    buckets = defaultdict(list)
    unknown = 0
    for a in activities:
        try:
            day = date.fromisoformat(str(a.get("date", ""))[:10])
        except ValueError:
            unknown += 1
            continue
        sport = (a.get("sport_type") or "").lower()
        kind = (
            "strength"
            if any(x in sport for x in ("weight", "strength", "workout"))
            else (
                "cycling"
                if any(x in sport for x in ("ride", "cycl"))
                else "running" if "run" in sport else "other"
            )
        )
        if day > today:
            period = "future (coarsened)"
        elif day >= cutoff:
            period = "week " + (day - timedelta(days=day.weekday())).isoformat()
        elif day.year * 12 + day.month >= month_cutoff:
            period = "month " + day.strftime("%Y-%m")
        else:
            period = "earlier (coarsened)"
        buckets[(period, kind)].append((day, a))
    if not buckets and not unknown:
        return ""
    lines = [
        "## Older Activities (summarized; individual details excluded)",
        "Totals cover summarized records only; recent records may share these periods. "
        "Weekly totals cover preceding 12 weeks; older months and coarsened earlier periods follow.",
    ]
    for (period, kind), rows in sorted(buckets.items()):
        dates = [d for d, _ in rows]

        def total(field):
            return sum(a.get(field) or 0 for _, a in rows)

        def total_in(field, qty):
            return f"{unit_label(qty, units)}={convert(total(field), qty, units):.2f}"

        lines.append(
            f"{period} | {kind} | {min(dates)}..{max(dates)} | count={len(rows)} | "
            f"distance_{total_in('distance_m', Quantity.DISTANCE)} | "
            f'minutes={total("moving_time_s")/60:.1f} | '
            f"elevation_{total_in('elevation_gain_m', Quantity.ELEVATION)} | "
            f'sets={total("total_sets")} | volume_{total_in("total_volume_kg", Quantity.MASS)}'
        )
    if unknown:
        lines.append(f"Omitted: {unknown} activities with missing or invalid dates.")
    return "\n".join(lines)
