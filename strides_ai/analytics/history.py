"""Training history: weekly hours (stacked by intensity) and climbing, vs last year and 42d avg.

Pure and deterministic: takes `today` and `covered_through` explicitly.
- Weekly buckets are Monday-Sunday over the mode's cardio sports with `gate_duration` applied.
- Covered week with no activities = 0; week after `covered_through` = None ("not synced");
  partially covered week = marked "partial"; weeks before the first activity = None ("no_data").
- Intensity weights moving minutes by all 5 stored HR zones; rows missing zones go into
  "No heart rate" (never counted as easy).
- 42-day average = `cardio.compute_atl_ctl` CTL * 7 (hours/week), None after `covered_through`.
- Same week last year = week - 52 weeks, None before the first activity.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal, Optional

from pydantic import BaseModel

from ..activity_types import CYCLE_TYPES, RUN_TYPES
from ..dates import parse_day
from ..recording_quality import gate_duration
from ..units import UnitSystem
from . import cardio
from .adapters import _hr_zone_pct, to_cardio_analytics
from .aggregation import monday_of

CARDIO_TYPES = RUN_TYPES | CYCLE_TYPES
VALID_WEEKS = (26, 52)


class HistoryWeekPoint(BaseModel):
    week_start: str
    status: Literal["covered", "partial", "not_synced", "no_data"]
    total_hours: Optional[float] = None
    easy_hours: Optional[float] = None
    moderate_hours: Optional[float] = None
    hard_hours: Optional[float] = None
    no_hr_hours: Optional[float] = None
    ctl_hours_per_week: Optional[float] = None
    last_year_hours: Optional[float] = None
    climb_m: Optional[float] = None
    last_year_climb_m: Optional[float] = None


class RecentComparison(BaseModel):
    recent_avg_hours: Optional[float] = None
    last_year_avg_hours: Optional[float] = None
    delta_pct: Optional[int] = None
    sentence: str


class YtdComparison(BaseModel):
    year: Optional[int] = None
    ytd_hours: Optional[float] = None
    last_year_ytd_hours: Optional[float] = None
    delta_pct: Optional[int] = None
    sentence: str


class IntensityMix(BaseModel):
    easy_pct: Optional[int] = None
    moderate_pct: Optional[int] = None
    hard_pct: Optional[int] = None
    no_hr_pct: Optional[int] = None
    indoor_easy_pct: Optional[int] = None
    outdoor_easy_pct: Optional[int] = None
    sentence: str


class HistoryPayload(BaseModel):
    as_of: Optional[str] = None
    mode: str
    unit_system: str
    weeks_requested: int
    has_data: bool
    weeks: list[HistoryWeekPoint] = []
    recent_4wk: RecentComparison
    ytd: YtdComparison
    intensity_12wk: IntensityMix
    max_hr_setting: Optional[int] = None
    highest_recorded_hr: Optional[int] = None
    methodology: str


def _mode_sport_types(mode: str) -> frozenset[str]:
    if mode == "running":
        return RUN_TYPES
    if mode == "cycling":
        return CYCLE_TYPES
    return CARDIO_TYPES


def _same_day_last_year(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return date(d.year - 1, 2, 28)


def _finite_pos(val: object) -> Optional[float]:
    if (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(val)
        and val > 0
    ):
        return float(val)
    return None


def _valid_zones(row: dict) -> Optional[dict[str, float]]:
    if any(isinstance(row.get(f"hr_zone_{i}_pct"), bool) for i in range(1, 6)):
        return None
    return _hr_zone_pct(row)


def build_history(
    activity_rows: list[dict],
    mode: str,
    units: UnitSystem,
    today: date,
    covered_through: Optional[date],
    *,
    weeks: int = 26,
    max_hr_setting: Optional[int] = None,
) -> HistoryPayload:
    """Build weekly hours/climbing history and the three plain-English summary sentences."""
    units = UnitSystem.parse(units)
    span_weeks = 52 if weeks == 52 else 26
    mode_types = _mode_sport_types(mode)

    # Filter to mode's cardio sports and apply bad-recording duration gate.
    filtered: list[tuple[date, dict]] = []
    for raw in activity_rows:
        if raw.get("sport_type") not in mode_types:
            continue
        day = parse_day(raw.get("date"))
        if day is None:
            continue
        if covered_through is not None and day > covered_through:
            continue
        filtered.append((day, gate_duration(raw)))

    first_date = min((d for d, _ in filtered), default=None)

    # Highest recorded max HR since Jan 1 of prior year (e.g. 2025 for 2026)
    hr_since_year = (covered_through or today).year - 1
    hr_since = date(hr_since_year, 1, 1)
    recorded_max_hrs = [
        int(round(val))
        for d, r in filtered
        if d >= hr_since and (val := _finite_pos(r.get("max_hr"))) is not None
    ]
    highest_recorded_hr = max(recorded_max_hrs) if recorded_max_hrs else None

    hr_note = ""
    if max_hr_setting is not None and highest_recorded_hr is not None:
        hr_note = (
            f" Heart-rate zones use your max HR setting ({max_hr_setting} bpm; "
            f"highest recorded since {hr_since_year} is {highest_recorded_hr} bpm)."
        )
    elif max_hr_setting is not None:
        hr_note = f" Heart-rate zones use your max HR setting ({max_hr_setting} bpm)."

    methodology = (
        "Monday-Sunday weeks over the active mode's cardio activities with unreliable recordings "
        "excluded from time totals (distance and climbing still count). Easy = Z1-Z2, Moderate = "
        "Z3, Hard = Z4-Z5; sessions without all 5 HR zones appear as No heart rate and are never "
        "counted as easy. The 42-day average is CTL * 7 (hours/week). Weeks after your last sync "
        "are blank, never zero." + hr_note
    )

    if covered_through is None or first_date is None:
        empty_msg = (
            "No synced activities yet."
            if covered_through is None
            else "No activities recorded for this mode yet."
        )
        return HistoryPayload(
            as_of=covered_through.isoformat() if covered_through else None,
            mode=mode,
            unit_system=units.value,
            weeks_requested=span_weeks,
            has_data=False,
            weeks=[],
            recent_4wk=RecentComparison(sentence=empty_msg),
            ytd=YtdComparison(sentence=empty_msg),
            intensity_12wk=IntensityMix(sentence=empty_msg),
            max_hr_setting=max_hr_setting,
            highest_recorded_hr=highest_recorded_hr,
            methodology=methodology,
        )

    # Aggregate weekly buckets across all history (for current span + last-year lookup).
    wk_easy: dict[date, float] = defaultdict(float)
    wk_mod: dict[date, float] = defaultdict(float)
    wk_hard: dict[date, float] = defaultdict(float)
    wk_no_hr: dict[date, float] = defaultdict(float)
    wk_total: dict[date, float] = defaultdict(float)
    wk_climb: dict[date, float] = defaultdict(float)

    for day, row in filtered:
        wk = monday_of(day)
        elev = _finite_pos(row.get("elevation_gain_m"))
        if elev is not None:
            wk_climb[wk] += elev
        mt = _finite_pos(row.get("moving_time_s"))
        if mt is None:
            continue
        hrs = mt / 3600.0
        wk_total[wk] += hrs
        zones = _valid_zones(row)
        if zones:
            z_sum = sum(zones.values())
            scale = hrs / z_sum
            wk_easy[wk] += (zones["Z1"] + zones["Z2"]) * scale
            wk_mod[wk] += zones["Z3"] * scale
            wk_hard[wk] += (zones["Z4"] + zones["Z5"]) * scale
        else:
            wk_no_hr[wk] += hrs

    # 42-day average (CTL * 7) computed up to `covered_through`.
    ctl_by_date: dict[str, float] = {}
    atl_ctl = cardio.compute_atl_ctl(
        to_cardio_analytics([r for _, r in filtered]), "km", covered_through
    )
    if atl_ctl.available:
        ctl_by_date = {p.date: p.ctl for p in atl_ctl.data}

    end_monday = monday_of(today)
    start_monday = end_monday - timedelta(weeks=span_weeks - 1)

    series: list[HistoryWeekPoint] = []
    for i in range(span_weeks):
        wk = start_monday + timedelta(weeks=i)
        wk_end = wk + timedelta(days=6)

        if wk > covered_through:
            status: Literal["covered", "partial", "not_synced", "no_data"] = "not_synced"
            total_h = easy_h = mod_h = hard_h = no_hr_h = climb_m = ctl_wk = None
        elif wk_end < first_date:
            status = "no_data"
            total_h = easy_h = mod_h = hard_h = no_hr_h = climb_m = ctl_wk = None
        else:
            status = "covered" if wk_end <= covered_through else "partial"
            total_h = round(wk_total.get(wk, 0.0), 2)
            easy_h = round(wk_easy.get(wk, 0.0), 2)
            mod_h = round(wk_mod.get(wk, 0.0), 2)
            hard_h = round(wk_hard.get(wk, 0.0), 2)
            no_hr_h = round(wk_no_hr.get(wk, 0.0), 2)
            climb_m = round(wk_climb.get(wk, 0.0), 1)
            ctl_day = min(wk_end, covered_through).isoformat()
            ctl_val = ctl_by_date.get(ctl_day)
            ctl_wk = round(ctl_val * 7.0, 2) if ctl_val is not None else None

        prev_wk = wk - timedelta(weeks=52)
        prev_wk_end = prev_wk + timedelta(days=6)
        if prev_wk_end < first_date:
            ly_h = None
            ly_climb = None
        else:
            ly_h = round(wk_total.get(prev_wk, 0.0), 2)
            ly_climb = round(wk_climb.get(prev_wk, 0.0), 1)

        series.append(
            HistoryWeekPoint(
                week_start=wk.isoformat(),
                status=status,
                total_hours=total_h,
                easy_hours=easy_h,
                moderate_hours=mod_h,
                hard_hours=hard_h,
                no_hr_hours=no_hr_h,
                ctl_hours_per_week=ctl_wk,
                last_year_hours=ly_h,
                climb_m=climb_m,
                last_year_climb_m=ly_climb,
            )
        )

    # ── Sentence 1: Last 4 full weeks vs same 4 weeks last year ───────────────
    cov_monday = monday_of(covered_through)
    last_full_monday = (
        cov_monday if covered_through.weekday() == 6 else cov_monday - timedelta(weeks=1)
    )
    recent_mondays = [last_full_monday - timedelta(weeks=k) for k in range(4)]
    recent_end = last_full_monday + timedelta(days=6)

    if recent_end < first_date:
        recent_4wk = RecentComparison(sentence="No full weeks of training recorded yet.")
    else:
        r_avg = sum(wk_total.get(w, 0.0) for w in recent_mondays) / 4.0
        ly_mondays = [w - timedelta(weeks=52) for w in recent_mondays]
        ly_end = ly_mondays[0] + timedelta(days=6)
        if first_date <= ly_end:
            ly_avg = sum(wk_total.get(w, 0.0) for w in ly_mondays) / 4.0
            delta = round((r_avg - ly_avg) / ly_avg * 100) if ly_avg > 0 else None
            delta_txt = f" ({delta:+d}%)" if delta is not None else ""
            recent_4wk = RecentComparison(
                recent_avg_hours=round(r_avg, 1),
                last_year_avg_hours=round(ly_avg, 1),
                delta_pct=delta,
                sentence=(
                    f"Last 4 full weeks: {r_avg:.1f} h/week vs {ly_avg:.1f} h/week "
                    f"a year ago{delta_txt}."
                ),
            )
        else:
            recent_4wk = RecentComparison(
                recent_avg_hours=round(r_avg, 1),
                sentence=f"Last 4 full weeks: {r_avg:.1f} h/week (no data from a year ago yet).",
            )

    # ── Sentence 2: Year to date vs same date last year ───────────────────────
    cur_year = covered_through.year
    ytd_start = date(cur_year, 1, 1)
    ytd_h = sum(
        (_finite_pos(r.get("moving_time_s")) or 0.0) / 3600.0
        for d, r in filtered
        if ytd_start <= d <= covered_through
    )
    prev_year = cur_year - 1
    prev_ytd_start = date(prev_year, 1, 1)
    prev_ytd_end = _same_day_last_year(covered_through)
    if first_date <= prev_ytd_end:
        prev_ytd_h = sum(
            (_finite_pos(r.get("moving_time_s")) or 0.0) / 3600.0
            for d, r in filtered
            if prev_ytd_start <= d <= prev_ytd_end
        )
        delta_ytd = round((ytd_h - prev_ytd_h) / prev_ytd_h * 100) if prev_ytd_h > 0 else None
        delta_txt = f" ({delta_ytd:+d}%)" if delta_ytd is not None else ""
        ytd = YtdComparison(
            year=cur_year,
            ytd_hours=round(ytd_h, 1),
            last_year_ytd_hours=round(prev_ytd_h, 1),
            delta_pct=delta_ytd,
            sentence=(
                f"Year to date: {ytd_h:.1f} h vs {prev_ytd_h:.1f} h by the same date "
                f"in {prev_year}{delta_txt}."
            ),
        )
    else:
        ytd = YtdComparison(
            year=cur_year,
            ytd_hours=round(ytd_h, 1),
            sentence=f"Year to date ({cur_year}): {ytd_h:.1f} h (no {prev_year} baseline).",
        )

    # ── Sentence 3: Last-12-week intensity mix ────────────────────────────────
    mix_start = last_full_monday - timedelta(weeks=11)
    mix_end = last_full_monday + timedelta(days=6)
    ez_m = mod_m = hd_m = zone_m = no_hr_m = 0.0
    in_ez = in_tot = out_ez = out_tot = 0.0
    for d, r in filtered:
        if not (mix_start <= d <= mix_end):
            continue
        mt = _finite_pos(r.get("moving_time_s"))
        if mt is None:
            continue
        mins = mt / 60.0
        zones = _valid_zones(r)
        if not zones:
            no_hr_m += mins
            continue
        z_sum = sum(zones.values())
        e_part = (zones["Z1"] + zones["Z2"]) * mins / z_sum
        m_part = zones["Z3"] * mins / z_sum
        h_part = (zones["Z4"] + zones["Z5"]) * mins / z_sum
        ez_m += e_part
        mod_m += m_part
        hd_m += h_part
        zone_m += mins
        if (r.get("sport_type") or "").startswith("Virtual"):
            in_ez += e_part
            in_tot += mins
        else:
            out_ez += e_part
            out_tot += mins

    total_mix_m = zone_m + no_hr_m
    if total_mix_m <= 0:
        intensity_12wk = IntensityMix(sentence="No timed activities in the last 12 full weeks.")
    elif zone_m <= 0:
        intensity_12wk = IntensityMix(
            no_hr_pct=100,
            sentence="No heart-rate zone data in the last 12 full weeks.",
        )
    else:
        ez_pct = round(ez_m / zone_m * 100)
        mod_pct = round(mod_m / zone_m * 100)
        hd_pct = round(hd_m / zone_m * 100)
        no_hr_pct = round(no_hr_m / total_mix_m * 100) if total_mix_m > 0 else 0
        in_easy_pct = round(in_ez / in_tot * 100) if in_tot > 0 else None
        out_easy_pct = round(out_ez / out_tot * 100) if out_tot > 0 else None

        sentence = f"Last 12 full weeks: {ez_pct}% easy, {mod_pct}% moderate, {hd_pct}% hard"
        if in_easy_pct is not None and out_easy_pct is not None:
            sentence += f" (indoor {in_easy_pct}% easy, outdoor {out_easy_pct}% easy)"
        sentence += "."
        if no_hr_pct >= 1:
            sentence += f" {no_hr_pct}% of time had no HR data."

        intensity_12wk = IntensityMix(
            easy_pct=ez_pct,
            moderate_pct=mod_pct,
            hard_pct=hd_pct,
            no_hr_pct=no_hr_pct,
            indoor_easy_pct=in_easy_pct,
            outdoor_easy_pct=out_easy_pct,
            sentence=sentence,
        )

    return HistoryPayload(
        as_of=covered_through.isoformat(),
        mode=mode,
        unit_system=units.value,
        weeks_requested=span_weeks,
        has_data=True,
        weeks=series,
        recent_4wk=recent_4wk,
        ytd=ytd,
        intensity_12wk=intensity_12wk,
        max_hr_setting=max_hr_setting,
        highest_recorded_hr=highest_recorded_hr,
        methodology=methodology,
    )
