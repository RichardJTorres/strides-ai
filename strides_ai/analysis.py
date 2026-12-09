"""Run analysis pipeline — stream fetching, metric computation, NL summary, deep-dive."""

import logging
import statistics
from typing import Callable

import httpx

from . import db
from .decoupling import (
    HIGH_CLIMB_M_PER_KM,
    NA_LABELS,
    decoupling_validity,
    gate_decoupling,
    gate_efficiency,
)
from .units import (
    DEFAULT_UNIT_SYSTEM,
    KM_PER_MILE,
    Quantity,
    UnitSystem,
    convert,
    describe_for_prompt,
    format_value,
    unit_label,
)

log = logging.getLogger(__name__)

STRAVA_STREAMS_URL = "https://www.strava.com/api/v3/activities/{id}/streams"
STREAM_KEYS = "time,distance,heartrate,velocity_smooth,cadence,altitude,watts"

# Thresholds are stored in SI. They were originally tuned in imperial, so each is written as
# the conversion of that original number to keep behavior identical. (HIGH_CLIMB_M_PER_KM lives
# in `decoupling`, which needs it without importing this module.)
PACE_FADE_NOTABLE_S_PER_KM = 15 / KM_PER_MILE  # 15 s/mi
PACE_FADE_SPLIT_S_PER_KM = 30 / KM_PER_MILE  # 30 s/mi

_DEEP_DIVE_SYSTEM_PROMPT_TEMPLATE = """\
You are a coach performing a detailed analysis of a single training activity.

The data table has these columns:
- ELAPSED: time since the start of the activity in HH:MM:SS format (NOT a clock time)
- PACE: running pace in min:sec per {pace_unit} where LOWER numbers mean FASTER running, or SPEED: cycling speed in {speed_unit}
- HR: heart rate in beats per minute (BPM)
- CAD: cadence in steps per minute (running) or RPM (cycling)
- ALT({alt_unit}): altitude in {alt_name} above sea level
- "-" in any column means the sensor did not record a value at that moment

Rows appear at roughly 60-second intervals plus extra rows wherever HR or pace changed sharply.

Do not ask follow-up questions. Analyse only the data provided and write your report now.

Cover each of these dimensions, citing ELAPSED times for specific observations:
1. Pacing strategy: is it even, a positive split (slowing), or a negative split (speeding up)?
2. Aerobic efficiency: how does heart rate behave relative to pace? Consider HR zone distribution, drift across the run, and what it reveals about fitness or fatigue.
3. Cadence: does it stay consistent or drop in the later stages?
4. Elevation: how do climbs and descents affect pace and heart rate?
5. Fatigue signs: look for pace fade, HR spike, or cadence collapse in the final third.

End with 3-5 specific, actionable coaching notes the athlete can apply to their next session.

Write all measurements in {units_desc}.\
"""


def deep_dive_system_prompt(units: UnitSystem = DEFAULT_UNIT_SYSTEM) -> str:
    imperial = UnitSystem.parse(units) is UnitSystem.IMPERIAL
    return _DEEP_DIVE_SYSTEM_PROMPT_TEMPLATE.format(
        pace_unit="mile" if imperial else "km",
        speed_unit=unit_label(Quantity.SPEED, units),
        alt_unit=unit_label(Quantity.ELEVATION, units),
        alt_name="feet" if imperial else "metres",
        units_desc=describe_for_prompt(units),
    )


def deep_dive_system_prompt_local(units: UnitSystem = DEFAULT_UNIT_SYSTEM) -> str:
    return DEEP_DIVE_SYSTEM_PROMPT_LOCAL + (
        f"\n\nWrite all measurements in {describe_for_prompt(units)}."
    )


DEEP_DIVE_SYSTEM_PROMPT_LOCAL = """\
You are a running and cycling coach. You will be given pre-computed metrics for a single training activity.

Write a coaching analysis in 4-6 paragraphs covering:
1. Pacing strategy - even effort, positive split (slowing), or negative split?
2. Heart rate drift - what does it reveal about aerobic fitness and fatigue?
3. Cadence - consistent or dropping under fatigue?
4. Overall fatigue signs and what they suggest about training load

End with 3-5 specific, actionable coaching notes the athlete can apply in their next session.

Use only the numbers provided. Do not ask follow-up questions.\
"""


class RateLimitError(Exception):
    """Raised when Strava returns HTTP 429."""


class StreamFetchError(Exception):
    """The streams could not be fetched (network failure or an unexpected HTTP status).

    Distinct from an empty result, which means the activity genuinely has no streams: treating
    a failure as "no streams" would relabel a real activity as a manual entry.
    """


class StravaAuthError(StreamFetchError):
    """Strava refused the token (401/403). Every further request would fail the same way."""


# ── Stream fetching ───────────────────────────────────────────────────────────


def fetch_activity_streams(activity_id: int, access_token: str) -> dict[str, list]:
    """
    Fetch time-series streams for an activity from Strava.

    Returns a dict of stream_name -> list of values.
    Returns {} when the activity has no stream data (404).
    Raises RateLimitError on HTTP 429, StravaAuthError on 401/403 and StreamFetchError on a
    network failure or any other unexpected status.
    """
    url = STRAVA_STREAMS_URL.format(id=activity_id)
    headers = {"Authorization": f"Bearer {access_token}"}
    params = {"keys": STREAM_KEYS, "key_by_type": "true"}

    try:
        with httpx.Client(timeout=30) as client:
            resp = client.get(url, headers=headers, params=params)
    except Exception as exc:
        raise StreamFetchError(f"stream fetch error for activity {activity_id}: {exc}") from exc

    if resp.status_code == 429:
        raise RateLimitError(f"Rate limited fetching streams for activity {activity_id}")

    if resp.status_code == 404:
        return {}

    if resp.status_code in (401, 403):
        raise StravaAuthError(f"Strava refused the token (HTTP {resp.status_code})")

    if resp.status_code != 200:
        raise StreamFetchError(f"stream fetch HTTP {resp.status_code} for activity {activity_id}")

    raw = resp.json()
    # Strava returns key_by_type as a dict of stream_name -> {data: [...], ...}
    return {name: stream_obj["data"] for name, stream_obj in raw.items()}


# ── Metric helpers ────────────────────────────────────────────────────────────


def _cardiac_decoupling(hr: list, velocity: list) -> float | None:
    """
    Cardiac decoupling = ((second-half HR/velocity ratio - first-half ratio) / first-half ratio) * 100.
    Filters out samples where velocity < 0.5 m/s (stops/walking).
    """
    try:
        if not hr or not velocity or len(hr) != len(velocity):
            return None

        # Filter moving samples
        pairs = [(h, v) for h, v in zip(hr, velocity) if v is not None and v >= 0.5 and h]
        if len(pairs) < 10:
            return None

        mid = len(pairs) // 2
        first_half = pairs[:mid]
        second_half = pairs[mid:]

        ratio1 = statistics.mean(h / v for h, v in first_half)
        ratio2 = statistics.mean(h / v for h, v in second_half)

        if ratio1 == 0:
            return None

        return ((ratio2 - ratio1) / ratio1) * 100
    except Exception:
        return None


def _hr_zones(hr: list, max_hr: int) -> dict[str, float] | None:
    """
    Compute HR zone distribution as percentages.
    Zones: Z1 <60%, Z2 60-70%, Z3 70-80%, Z4 80-90%, Z5 >90% of max_hr.
    """
    try:
        valid = [h for h in hr if h and h > 0]
        if not valid:
            return None

        total = len(valid)
        counts = [0, 0, 0, 0, 0]

        for h in valid:
            pct = h / max_hr
            if pct < 0.60:
                counts[0] += 1
            elif pct < 0.70:
                counts[1] += 1
            elif pct < 0.80:
                counts[2] += 1
            elif pct < 0.90:
                counts[3] += 1
            else:
                counts[4] += 1

        return {
            "hr_zone_1_pct": round(counts[0] / total * 100, 2),
            "hr_zone_2_pct": round(counts[1] / total * 100, 2),
            "hr_zone_3_pct": round(counts[2] / total * 100, 2),
            "hr_zone_4_pct": round(counts[3] / total * 100, 2),
            "hr_zone_5_pct": round(counts[4] / total * 100, 2),
        }
    except Exception:
        return None


def _pace_fade_s_per_km(velocity: list) -> float | None:
    """
    Pace fade = last-third avg pace (s/km) minus first-third avg pace (s/km).
    Positive = slowing, negative = negative split.
    Filters near-zero velocity (< 0.5 m/s).
    """
    try:
        moving = [v for v in velocity if v is not None and v >= 0.5]
        if len(moving) < 9:
            return None

        third = len(moving) // 3
        first_third = moving[:third]
        last_third = moving[-third:]

        def avg_pace_s_per_km(velocities: list) -> float:
            return statistics.mean(1000 / v for v in velocities)

        return round(avg_pace_s_per_km(last_third) - avg_pace_s_per_km(first_third), 2)
    except Exception:
        return None


def _cadence_stats(cadence: list, is_run: bool) -> tuple[float | None, float | None]:
    """
    Compute mean and std dev of cadence.
    Doubles raw values for runs (Strava sends half-cadence for running).
    """
    try:
        multiplier = 2 if is_run else 1
        valid = [c * multiplier for c in cadence if c and c > 0]
        if not valid:
            return None, None
        mean = round(statistics.mean(valid), 2)
        std = round(statistics.stdev(valid), 2) if len(valid) >= 2 else None
        return mean, std
    except Exception:
        return None, None


def _effort_efficiency_raw(avg_pace_s_per_km: float | None, avg_hr: float | None) -> float | None:
    """
    Raw efficiency = avg_pace_s_per_km / avg_hr.
    Lower = more efficient (faster pace at lower HR).
    """
    try:
        if avg_pace_s_per_km is None or avg_hr is None or avg_hr <= 0:
            return None
        return round(avg_pace_s_per_km / avg_hr, 4)
    except Exception:
        return None


def _elevation_metrics(
    elevation_gain_m: float | None, distance_m: float
) -> tuple[float | None, int | None]:
    """
    Compute climbing ratio (m gained per km) and high-elevation flag from the activity's
    summary elevation_gain_m (set at sync time from Strava's total_elevation_gain) — not the
    altitude stream. The stream is fetched fresh at analysis time and is often empty right after
    upload (Strava's elevation correction hasn't finished yet), which left this metric
    permanently null for activities analyzed immediately after sync. elevation_gain_m and
    distance_m are both already known at sync time, so no stream dependency is needed here.
    """
    try:
        if elevation_gain_m is None or distance_m <= 0:
            return None, None

        per_km = round(elevation_gain_m / (distance_m / 1000), 2)
        flag = 1 if per_km > HIGH_CLIMB_M_PER_KM else 0
        return per_km, flag
    except Exception:
        return None, None


def _suffer_mismatch(
    suffer_score: int | None, z4_pct: float | None, z5_pct: float | None
) -> int | None:
    """
    Flag potential HR data unreliability by comparing suffer score to Z4+Z5 time.
    """
    try:
        if suffer_score is None or z4_pct is None or z5_pct is None:
            return None
        high_intensity_pct = (z4_pct + z5_pct) / 100
        if suffer_score > 50 and high_intensity_pct < 0.15:
            return 1
        if suffer_score < 20 and high_intensity_pct > 0.30:
            return 1
        return 0
    except Exception:
        return None


# ── Metric computation ────────────────────────────────────────────────────────


def compute_metrics(streams: dict[str, list], activity: dict, max_hr: int = 190) -> dict:
    """
    Compute all derived metrics from stream data and the stored activity record.
    Returns a dict of column_name -> value ready for db.save_analysis().
    Each metric is computed independently; failures return None for that metric.
    """
    hr = streams.get("heartrate")
    velocity = streams.get("velocity_smooth")
    cadence = streams.get("cadence")

    sport_type = activity.get("sport_type", "")
    is_run = sport_type in db.RUN_TYPES
    distance_m = activity.get("distance_m") or 0

    metrics: dict = {}

    # Elevation (from the activity summary field — see _elevation_metrics docstring)
    climb_m_per_km, elev_flag = _elevation_metrics(activity.get("elevation_gain_m"), distance_m)

    # Cardiac decoupling — not computed on hilly courses: it compares the first and second
    # half of raw HR/velocity, so a climb-then-descend course measures terrain, not fatigue.
    metrics["cardiac_decoupling_pct"] = (
        _cardiac_decoupling(hr, velocity) if hr and velocity and not elev_flag else None
    )

    # HR zones
    zones = _hr_zones(hr, max_hr) if hr else None
    if zones:
        metrics.update(zones)
    else:
        for z in range(1, 6):
            metrics[f"hr_zone_{z}_pct"] = None

    # Pace fade
    metrics["pace_fade_s_per_km"] = _pace_fade_s_per_km(velocity) if velocity else None

    # Cadence stats — note: key "avg_cadence" maps to existing DB column
    cadence_mean, cadence_std = _cadence_stats(cadence, is_run) if cadence else (None, None)
    metrics["avg_cadence"] = cadence_mean
    metrics["cadence_std_dev"] = cadence_std

    # Effort efficiency (uses stored values from activity record)
    metrics["effort_efficiency_raw"] = _effort_efficiency_raw(
        activity.get("avg_pace_s_per_km"), activity.get("avg_hr")
    )

    metrics["climb_m_per_km"] = climb_m_per_km
    metrics["high_elevation_flag"] = elev_flag

    # Suffer score mismatch
    metrics["suffer_score_mismatch_flag"] = _suffer_mismatch(
        activity.get("suffer_score"),
        metrics.get("hr_zone_4_pct"),
        metrics.get("hr_zone_5_pct"),
    )

    return metrics


# ── Natural language summary ──────────────────────────────────────────────────


def build_analysis_summary(metrics: dict, units: UnitSystem = DEFAULT_UNIT_SYSTEM) -> str:
    """
    Generate a rule-based 1-3 sentence natural language summary of a run.
    Does not call any LLM. Deterministic, so it is re-rendered on read in the athlete's
    current unit system (see ``render_analysis_summary``).
    """
    parts = []
    metrics = gate_efficiency(gate_decoupling(metrics))

    # Lead with HR zone distribution — describes the nature of the effort
    z1 = metrics.get("hr_zone_1_pct")
    z2 = metrics.get("hr_zone_2_pct")
    z4 = metrics.get("hr_zone_4_pct")
    z5 = metrics.get("hr_zone_5_pct")

    if z1 is not None and z2 is not None:
        z12 = z1 + z2
        zones_available = [
            (1, z1),
            (2, z2),
            (3, metrics.get("hr_zone_3_pct") or 0),
            (4, z4 or 0),
            (5, z5 or 0),
        ]
        dominant = max(zones_available, key=lambda x: x[1])
        if z4 is not None and z5 is not None and z4 + z5 > 30:
            parts.append(f"High-intensity effort — {z4 + z5:.0f}% in Z4/Z5, {z12:.0f}% in Z1/Z2.")
        elif dominant[0] <= 2:
            parts.append(f"Aerobic effort — {z12:.0f}% time in Z1/Z2.")
        else:
            parts.append(f"Dominant effort Z{dominant[0]} ({dominant[1]:.0f}%).")

    # Effort efficiency score
    eff = metrics.get("effort_efficiency_score")
    if eff is not None:
        if eff >= 75:
            parts.append(f"Effort efficiency {eff:.0f}/100 — strong pace-for-HR output.")
        elif eff >= 50:
            parts.append(f"Effort efficiency {eff:.0f}/100.")
        else:
            parts.append(f"Effort efficiency {eff:.0f}/100 — below average pace-for-HR output.")

    # Pace fade
    pf = metrics.get("pace_fade_s_per_km")
    if pf is not None and abs(pf) > PACE_FADE_NOTABLE_S_PER_KM:
        fade = f"{convert(abs(pf), Quantity.PACE_DELTA, units):.0f}"
        fade_unit = unit_label(Quantity.PACE_DELTA, units)
        if pf > 0:
            parts.append(f"Positive pace fade of {fade} {fade_unit} in final third.")
        else:
            parts.append(f"Negative split — improved {fade} {fade_unit} in final third.")

    # Cardiac decoupling — flag only when notable
    cd = metrics.get("cardiac_decoupling_pct")
    if cd is not None and cd >= 5:
        if cd < 10:
            parts.append(
                f"Moderate cardiac decoupling ({cd:.1f}%) — interpret only for steady aerobic efforts."
            )
        else:
            parts.append(
                f"High cardiac decoupling ({cd:.1f}%) — interpret only for steady aerobic efforts."
            )

    # Elevation
    if metrics.get("high_elevation_flag"):
        climb = metrics.get("climb_m_per_km")
        if climb is not None:
            parts.append(
                f"Hilly course ({format_value(climb, Quantity.CLIMB_RATE, units)} elevation gain)."
            )

    # Suffer score mismatch
    if metrics.get("suffer_score_mismatch_flag"):
        parts.append("Note: HR data may be unreliable for this run.")

    if not parts:
        parts.append("Insufficient stream data for analysis summary.")

    return " ".join(parts)


def render_analysis_summary(row: dict, units: UnitSystem = DEFAULT_UNIT_SYSTEM) -> str | None:
    """The analysis summary for an activity row, in ``units``.

    Stored summaries were rendered in whatever units were active at analysis time. Both
    summary builders are deterministic, so completed analyses are rebuilt from the stored
    metrics; anything else (skipped/pending/manual) returns the stored text unchanged.
    """
    stored = row.get("analysis_summary")
    if row.get("analysis_status") != "done":
        return stored
    if row.get("sport_type") in db.LIFT_TYPES:
        if not row.get("exercises_json"):
            return stored
        from .hevy_analysis import compute_hevy_metrics

        return compute_hevy_metrics(row["exercises_json"], units).get("analysis_summary", stored)
    return build_analysis_summary(row, units)


# ── Top-level orchestrator ────────────────────────────────────────────────────


def _fetch_streams(activity_id: int, access_token: str) -> tuple[dict | None, str]:
    """
    Fetch streams for a single activity. No DB writes.

    Returns (streams, status) where status is one of:
        'ok'      — streams fetched successfully
        'skipped' — no stream data (manual entry / 404)
        'pending' — Strava rate limit hit
        'error'   — unexpected failure
    """
    try:
        streams = fetch_activity_streams(activity_id, access_token)
    except RateLimitError:
        log.warning("rate limited — activity %s will be retried", activity_id)
        return None, "pending"
    except StravaAuthError:
        raise  # stop the whole batch: no other activity can be fetched with this token
    except Exception as exc:
        log.error("stream fetch failed for activity %s: %s", activity_id, exc)
        return None, "error"
    return ({}, "skipped") if not streams else (streams, "ok")


def _process_streams(
    activity: dict,
    streams: dict,
    max_hr: int = 190,
    *,
    persist_streams: bool = True,
) -> str:
    """
    Compute metrics from already-fetched streams and persist to the DB.
    No HTTP calls — safe to call sequentially while streams were fetched in parallel.

    When ``persist_streams`` is True (freshly fetched from Strava), the raw streams are
    compressed and cached in ``activity_streams`` before metric computation so future
    reanalysis, Deep Dives, and charts need no Strava API calls.

    Returns 'done', 'skipped', or 'error'.
    """
    activity_id = activity["id"]

    if not streams:
        db.save_analysis(
            activity_id,
            {
                "analysis_status": "skipped",
                "analysis_summary": "Manual activity — no stream data available.",
            },
        )
        return "skipped"

    if persist_streams:
        try:
            db.save_activity_streams(activity_id, streams)
        except Exception as exc:
            log.warning("failed to cache streams for activity %s: %s", activity_id, exc)

    try:
        # Sync hands us the raw Strava payload (distance, total_elevation_gain); metrics read the
        # normalized, SI-based columns (distance_m, elevation_gain_m, avg_hr, ...) from the DB.
        stored = db.get_activity(activity_id) or {}
        activity_row = {**activity, **stored}
        metrics = compute_metrics(streams, activity_row, max_hr=max_hr)
        # The summary is re-rendered on read; merging the row lets it gate decoupling the same way.
        summary = build_analysis_summary({**activity_row, **metrics})
        metrics["analysis_summary"] = summary
        metrics["analysis_status"] = "done"

        # Remove None values so we don't overwrite existing data with NULL
        metrics = {k: v for k, v in metrics.items() if v is not None}

        db.save_analysis(activity_id, metrics)

        computed = [
            k
            for k, v in metrics.items()
            if v is not None and k not in ("analysis_status", "analysis_summary")
        ]
        log.info("activity %s analyzed — %d metrics computed", activity_id, len(computed))
        return "done"

    except Exception as exc:
        log.error("analysis failed for activity %s: %s", activity_id, exc, exc_info=True)
        db.save_analysis(activity_id, {"analysis_status": "error"})
        return "error"


def analyze_activity(
    activity: dict,
    access_token: str | Callable[[], str] | None,
    max_hr: int = 190,
    renormalize: bool = True,
    *,
    use_cache: bool = True,
) -> str:
    """
    Compute metrics, generate summary, and persist to the DB.

    Reads locally cached streams from ``activity_streams`` first when ``use_cache`` is True,
    avoiding Strava API calls on reanalysis. On a cache miss, fetches from Strava (resolving
    ``access_token`` lazily when a callable is given) and caches the streams for future use.

    Pass renormalize=False when calling in a batch — the caller is responsible
    for calling db.renormalize_effort_efficiency() once after the batch completes.

    Returns:
        'done'    — analysis completed successfully
        'pending' — Strava rate limit hit; activity marked for retry
        'skipped' — no stream data available (manual entry)
        'error'   — unexpected failure
    """
    activity_id = activity["id"]
    cached = db.get_activity_streams(activity_id) if use_cache else None

    if cached is not None:
        status = _process_streams(activity, cached, max_hr=max_hr, persist_streams=False)
    else:
        token = access_token() if callable(access_token) else access_token
        if not token:
            raise StravaAuthError("Strava access token required to fetch uncached activity streams")
        streams, fetch_status = _fetch_streams(activity_id, token)

        if fetch_status == "pending":
            db.save_analysis(activity_id, {"analysis_status": "pending"})
            return "pending"
        if fetch_status == "error":
            db.save_analysis(activity_id, {"analysis_status": "error"})
            return "error"

        status = _process_streams(activity, streams, max_hr=max_hr, persist_streams=True)

    if renormalize and status == "done":
        db.renormalize_effort_efficiency()
    return status


# ── Deep-dive stream condensation ─────────────────────────────────────────────


def condense_streams_for_deep_dive(
    streams: dict[str, list],
    activity: dict,
    interval_s: int = 60,
    units: UnitSystem = DEFAULT_UNIT_SYSTEM,
) -> str:
    """
    Format stream data as a compact text table for LLM deep-dive analysis.
    Downsamples to ~60s intervals plus inflection points where any metric
    changes by > 10% within a 2-minute window.
    Targets < 2000 tokens for Ollama compatibility.
    """
    time_stream = streams.get("time", [])
    hr_stream = streams.get("heartrate", [])
    velocity_stream = streams.get("velocity_smooth", [])
    cadence_stream = streams.get("cadence", [])
    altitude_stream = streams.get("altitude", [])

    n = len(time_stream)
    if n == 0:
        return "No stream data available."

    sport_type = activity.get("sport_type", "")
    is_run = sport_type in db.RUN_TYPES

    def safe_get(lst: list, i: int):
        return lst[i] if lst and i < len(lst) else None

    def fmt_pace(v):
        if v is None or v <= 0:
            return "-"
        return format_value(1000 / v, Quantity.PACE, units)

    def fmt_speed(v):
        if v is None or v <= 0:
            return "-"
        return format_value(v, Quantity.SPEED, units).replace(" ", "")

    def fmt_cadence(c):
        if c is None:
            return "-"
        val = c * 2 if is_run else c
        return str(int(val))

    # Build row indices: always include 60s-interval samples
    sample_indices = set()
    last_t = -interval_s
    for i, t in enumerate(time_stream):
        if t - last_t >= interval_s:
            sample_indices.add(i)
            last_t = t

    # Add inflection points — indices where HR or pace changes > 10% over 2-min window
    window = 120  # seconds
    for i in range(n):
        t_i = time_stream[i]
        # Find index ~2 minutes earlier
        j = i
        while j > 0 and time_stream[j] > t_i - window:
            j -= 1

        hr_i = safe_get(hr_stream, i)
        hr_j = safe_get(hr_stream, j)
        v_i = safe_get(velocity_stream, i)
        v_j = safe_get(velocity_stream, j)

        if hr_i and hr_j and hr_j > 0 and abs(hr_i - hr_j) / hr_j > 0.10:
            sample_indices.add(i)
        if v_i and v_j and v_j > 0 and abs(v_i - v_j) / v_j > 0.10:
            sample_indices.add(i)

    rows = sorted(sample_indices)

    # Build header
    pace_col = "PACE" if is_run else "SPEED"
    alt_col = f"ALT({unit_label(Quantity.ELEVATION, units)})"
    lines = [
        f"Activity: {activity.get('name', 'Unknown')} | {activity.get('date', '')} | "
        f"Distance: {format_value(activity.get('distance_m') or 0, Quantity.DISTANCE, units)}",
        "",
        f"{'ELAPSED':>8} | {pace_col:>9} | {'HR':>5} | {'CAD':>5} | {alt_col:>7}",
        "-" * 46,
    ]

    for i in rows:
        t = time_stream[i]
        v = safe_get(velocity_stream, i)

        # Skip rows where the athlete is effectively stopped — velocity < 0.5 m/s
        # produces extreme pace values (e.g. 268:13/km) that confuse LLMs.
        if v is not None and v < 0.5:
            continue

        elapsed = f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}"
        hr = safe_get(hr_stream, i)
        cad = safe_get(cadence_stream, i)
        alt = safe_get(altitude_stream, i)

        pace_str = fmt_pace(v) if is_run else fmt_speed(v)
        hr_str = str(int(hr)) if hr else "-"
        cad_str = fmt_cadence(cad)
        alt_str = format_value(alt, Quantity.ELEVATION, units, with_label=False, empty="-")

        lines.append(f"{elapsed:>8} | {pace_str:>9} | {hr_str:>5} | {cad_str:>5} | {alt_str:>7}")

    text = "\n".join(lines)

    rpe = activity.get("perceived_exertion")
    if rpe is not None:
        text += f"\n\nPerceived exertion (RPE): {rpe:g}/10"

    notes = activity.get("user_notes", "")
    if notes and notes.strip():
        text += f"\n\nAthlete notes:\n{notes.strip()}"

    return text


# ── Pre-computed brief for local models ───────────────────────────────────────


def build_precomputed_brief(
    streams: dict[str, list], activity: dict, units: UnitSystem = DEFAULT_UNIT_SYSTEM
) -> str:
    """
    Derive key metrics from the stream data and return a structured prose brief.

    Used with local models (Ollama) that struggle to reason over raw tables.
    The model receives computed facts rather than raw data, reducing the task
    to generating coaching commentary instead of performing the analysis itself.
    """
    time_s = streams.get("time", [])
    hr = streams.get("heartrate", [])
    velocity = streams.get("velocity_smooth", [])
    cadence = streams.get("cadence", [])

    sport_type = activity.get("sport_type", "")
    is_run = sport_type in db.RUN_TYPES
    distance_m = activity.get("distance_m") or 0

    # Duration
    duration_s = time_s[-1] if time_s else (activity.get("moving_time_s") or 0)
    h, rem = divmod(int(duration_s), 3600)
    m, s = divmod(rem, 60)
    duration_str = f"{h}h {m:02d}m {s:02d}s" if h else f"{m}m {s:02d}s"

    # Moving velocity samples for split analysis
    moving_v = [v for v in velocity if v is not None and v >= 0.5]
    third = max(1, len(moving_v) // 3)

    def _fmt_pace(v: float | None) -> str:
        if not v or v <= 0:
            return "-"
        return format_value(1000 / v, Quantity.PACE, units)

    def _mean(lst: list) -> float | None:
        return statistics.mean(lst) if lst else None

    # Pace lines
    avg_pace_str = _fmt_pace(_mean(moving_v))
    first_pace_str = _fmt_pace(_mean(moving_v[:third])) if len(moving_v) >= 3 else "-"
    last_pace_str = _fmt_pace(_mean(moving_v[-third:])) if len(moving_v) >= 3 else "-"
    pace_fade = _pace_fade_s_per_km(velocity)
    if pace_fade is not None:
        fade = format_value(pace_fade, Quantity.PACE_DELTA, units)
        if pace_fade > PACE_FADE_SPLIT_S_PER_KM:
            fade_label = f"{fade} (positive split — slowing)"
        elif pace_fade < -PACE_FADE_SPLIT_S_PER_KM:
            fade_label = f"{fade} (negative split — speeding up)"
        else:
            fade_label = f"{fade} (even pace)"
    else:
        fade_label = "-"

    # HR lines
    valid_hr = [x for x in hr if x and x > 0]
    avg_hr = round(_mean(valid_hr)) if valid_hr else None
    hr_third = max(1, len(valid_hr) // 3)
    first_hr = round(_mean(valid_hr[:hr_third])) if len(valid_hr) >= 3 else None
    last_hr = round(_mean(valid_hr[-hr_third:])) if len(valid_hr) >= 3 else None
    if first_hr and last_hr and first_hr > 0:
        delta_bpm = last_hr - first_hr
        delta_pct = delta_bpm / first_hr * 100
        hr_drift_str = (
            f"+{delta_bpm} bpm ({delta_pct:.1f}% rise)"
            if delta_bpm >= 0
            else f"{delta_bpm} bpm ({delta_pct:.1f}%)"
        )
    else:
        hr_drift_str = "-"

    # Cardiac decoupling (only where speed tracks effort; see decoupling.py)
    climb_for_gate, _ = _elevation_metrics(activity.get("elevation_gain_m"), distance_m)
    valid, na_reason = decoupling_validity(
        {
            "sport_type": sport_type,
            "moving_time_s": activity.get("moving_time_s") or duration_s,
            "climb_m_per_km": climb_for_gate,
        }
    )
    cd = _cardiac_decoupling(hr, velocity) if valid else None
    if not valid:
        cd_str = f"n/a ({NA_LABELS[na_reason]})"
    elif cd is not None:
        cd_str = (
            f"{cd:.1f}% (not excluded by terrain, sport or duration; confirm a steady aerobic "
            "effort from the streams before drawing fitness conclusions; intervals and "
            "progressions are not drift tests)"
        )
    else:
        cd_str = "-"

    # Cadence lines
    cad_mean, _ = _cadence_stats(cadence, is_run)
    multiplier = 2 if is_run else 1
    valid_cad = [c * multiplier for c in cadence if c and c > 0]
    cad_third = max(1, len(valid_cad) // 3)
    first_cad = round(_mean(valid_cad[:cad_third])) if len(valid_cad) >= 3 else None
    last_cad = round(_mean(valid_cad[-cad_third:])) if len(valid_cad) >= 3 else None
    unit = "spm" if is_run else "rpm"
    if cad_mean:
        cad_str = f"{cad_mean:.0f} {unit} avg"
        if first_cad and last_cad:
            cad_str += f" | First third: {first_cad} {unit} | Last third: {last_cad} {unit} ({last_cad - first_cad:+d})"
    else:
        cad_str = "-"

    # Elevation
    elev_gain_m = activity.get("elevation_gain_m") or 0
    climb_m_per_km, _ = _elevation_metrics(activity.get("elevation_gain_m"), distance_m)
    elev_str = f"{format_value(elev_gain_m, Quantity.ELEVATION, units)} total gain"
    if climb_m_per_km:
        elev_str += f" ({format_value(climb_m_per_km, Quantity.CLIMB_RATE, units)})"

    sport_label = "Running" if is_run else "Cycling"
    pace_label = "Pace" if is_run else "Speed"

    lines = [
        f"Activity: {activity.get('name', 'Unknown')} | {activity.get('date', '')}",
        f"Sport: {sport_label} | Distance: {format_value(distance_m, Quantity.DISTANCE, units)} | "
        f"Duration: {duration_str}",
        "",
        "Pre-computed metrics:",
        f"- Avg {pace_label}: {avg_pace_str} | First third: {first_pace_str} | Last third: {last_pace_str} | Trend: {fade_label}",
        f"- Avg HR: {avg_hr or '-'} bpm | First third: {first_hr or '-'} bpm | Last third: {last_hr or '-'} bpm | Drift: {hr_drift_str}",
        f"- Cardiac decoupling: {cd_str}",
        f"- Cadence: {cad_str}",
        f"- Elevation: {elev_str}",
    ]

    rpe = activity.get("perceived_exertion")
    if rpe is not None:
        lines += ["", f"Perceived exertion (RPE): {rpe:g}/10"]

    notes = activity.get("user_notes", "")
    if notes and notes.strip():
        lines += ["", f"Athlete notes: {notes.strip()}"]

    return "\n".join(lines)
