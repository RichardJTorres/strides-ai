"""Builds a single-activity text block for chat attachments.

Used when the athlete explicitly attaches one activity to a chat turn (from
the composer's activity picker, or the Activities panel's "Discuss in chat"
bridge). Distinct from the terse per-row training log in coach.py: this is
the full detail for exactly one activity, including Deep Dive and notes,
sent only for the turn it's attached to.
"""

from .db.models import LIFT_TYPES, RUN_TYPES, Activity
from .decoupling import EFFICIENCY_NA_LABELS, gate_decoupling, gate_efficiency, na_text
from .readiness import render_day_readiness
from .units import DEFAULT_UNIT_SYSTEM, UnitSystem, format_speed_from_pace


def _format_duration(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"


def _measured(activity: dict, field: str, units: UnitSystem) -> str | None:
    m = Activity.measure_field(activity, field, units)
    return m.formatted if m else None


def _cardio_stats_line(activity: dict, units: UnitSystem) -> str:
    sport = activity.get("sport_type") or ""
    is_run = sport in RUN_TYPES
    parts = []
    distance = _measured(activity, "distance_m", units)
    if distance:
        parts.append(f"Distance: {distance}")
    duration = _format_duration(activity.get("moving_time_s"))
    if duration:
        parts.append(f"Duration: {duration}")
    pace_speed = (
        _measured(activity, "avg_pace_s_per_km", units)
        if is_run
        else format_speed_from_pace(activity.get("avg_pace_s_per_km"), units, empty="")
    )
    if pace_speed:
        parts.append(f"{'Pace' if is_run else 'Speed'}: {pace_speed}")
    if activity.get("avg_hr") is not None:
        parts.append(f"Avg HR: {round(activity['avg_hr'])} bpm")
    if activity.get("max_hr") is not None:
        parts.append(f"Max HR: {activity['max_hr']} bpm")
    elevation = _measured(activity, "elevation_gain_m", units)
    if elevation:
        parts.append(f"Elevation gain: {elevation}")
    return " | ".join(parts) if parts else "No stats recorded."


def _lifting_stats_line(activity: dict, units: UnitSystem) -> str:
    parts = []
    duration = _format_duration(activity.get("moving_time_s"))
    if duration:
        parts.append(f"Duration: {duration}")
    if activity.get("total_sets") is not None:
        parts.append(f"Sets: {activity['total_sets']}")
    volume = _measured(activity, "total_volume_kg", units)
    if volume:
        parts.append(f"Volume: {volume}")
    return " | ".join(parts) if parts else "No stats recorded."


def _computed_metrics_line(activity: dict, units: UnitSystem) -> str | None:
    parts = []
    activity = gate_decoupling(activity)
    if activity.get("cardiac_decoupling_pct") is not None:
        parts.append(f"cardiac decoupling {activity['cardiac_decoupling_pct']:.1f}%")
    elif na_text(activity):
        parts.append(f"cardiac decoupling {na_text(activity)}")
    activity = gate_efficiency(activity)
    if activity.get("effort_efficiency_score") is not None:
        parts.append(f"effort efficiency {activity['effort_efficiency_score']:.0f}/100")
    elif activity.get("efficiency_na_reason"):
        reason = EFFICIENCY_NA_LABELS[activity["efficiency_na_reason"]]
        parts.append(f"effort efficiency n/a ({reason})")
    pace_fade = _measured(activity, "pace_fade_s_per_km", units)
    if pace_fade:
        parts.append(f"pace fade {pace_fade}")
    if activity.get("avg_cadence") is not None:
        parts.append(f"cadence {activity['avg_cadence']:.0f}")
    climb = _measured(activity, "climb_m_per_km", units)
    if climb:
        parts.append(f"climbing ratio {climb}")
    zone_parts = [
        f"Z{z} {activity[f'hr_zone_{z}_pct']:.0f}%"
        for z in range(1, 6)
        if activity.get(f"hr_zone_{z}_pct") is not None
    ]
    if zone_parts:
        parts.append("HR zones " + " ".join(zone_parts))
    if activity.get("suffer_score_mismatch_flag"):
        parts.append("HR data may be unreliable (suffer score mismatch)")
    return "; ".join(parts) if parts else None


def build_activity_card(
    activity: dict,
    units: UnitSystem = DEFAULT_UNIT_SYSTEM,
    readiness: dict | None = None,
    readiness_baselines: dict | None = None,
) -> str:
    """
    Format one activity's full detail — stats, computed metrics, rule-based
    analysis, Deep Dive report, and athlete notes — as a text block suitable
    for a chat attachment, in ``units``. Every field is independently optional; a field
    with no data is described as missing rather than omitted silently.
    """
    name = activity.get("name") or "Untitled"
    date = activity.get("date") or "unknown date"
    sport = activity.get("sport_type") or ""
    is_lift = sport in LIFT_TYPES or (not sport and activity.get("exercises_json"))

    lines = [f"## Attached Activity: {name} ({date})"]
    if sport:
        lines.append(f"Sport: {sport}")

    lines.append(
        _lifting_stats_line(activity, units) if is_lift else _cardio_stats_line(activity, units)
    )

    from .analysis import render_analysis_summary

    summary = render_analysis_summary(activity, units)
    if summary:
        lines.append(f"Analysis: {summary}")
    elif activity.get("analysis_status") and activity["analysis_status"] != "done":
        lines.append(f"Analysis status: {activity['analysis_status']}.")
    else:
        lines.append("Analysis: not yet analyzed.")

    metrics_line = _computed_metrics_line(activity, units)
    if metrics_line:
        lines.append(f"Computed metrics: {metrics_line}.")

    if activity.get("perceived_exertion") is not None:
        lines.append(f"RPE: {activity['perceived_exertion']:g}/10")

    day_readiness = render_day_readiness(readiness, readiness_baselines)
    if day_readiness:
        lines.append(day_readiness)

    if activity.get("user_notes"):
        lines.append(f"Athlete notes: {activity['user_notes']}")

    if activity.get("deep_dive_report"):
        lines.append("Deep dive analysis:\n" + activity["deep_dive_report"])
    else:
        lines.append("Deep dive analysis: not yet run for this activity.")

    return "\n".join(lines)


def planned_workout_block(
    plan_row: dict | None,
    day=None,
    units: UnitSystem = DEFAULT_UNIT_SYSTEM,
    is_match: bool = True,
) -> str:
    """What was planned for an activity's day, for the deep-dive prompt. `plan_row` is the
    training_plan row for that date (None -> ""), `day` its compliance.DayCompliance if scored.
    `is_match` is False when the plan was matched to a different activity (or to none): the
    day's score then says nothing about this activity, so it is left out and the model is told."""
    if not plan_row:
        return ""
    from .db.models import PlanRow

    facts = [plan_row.get("workout_type") or "Workout"]
    if plan_row.get("distance_km"):
        facts.append(PlanRow.measure_field(plan_row, "distance_km", units).formatted)
    if plan_row.get("elevation_m"):
        facts.append(PlanRow.measure_field(plan_row, "elevation_m", units).formatted + " climbing")
    if plan_row.get("duration_min"):
        facts.append(f"{plan_row['duration_min']} min")
    if plan_row.get("intensity"):
        facts.append(f"{plan_row['intensity']} intensity")
    lines = ["## Planned workout for this day", "Planned: " + " · ".join(facts)]
    if plan_row.get("description"):
        lines.append(f"Goal / notes: {plan_row['description']}")
    if not is_match:
        lines.append(
            "This activity is NOT the one matched to that plan (different sport, or another "
            "activity that day was). Mention the plan only if it helps explain this session; do "
            "not judge this activity against it."
        )
        return "\n".join(lines)
    if day is not None:
        lines.append(f"Plan-vs-actual: {day.status.value} — {day.note}")
    lines.append(
        "In your report, say whether the activity did what this plan intended (effort, distance, "
        "terrain). If it was clearly a different session, say so instead of forcing a comparison."
    )
    return "\n".join(lines)
