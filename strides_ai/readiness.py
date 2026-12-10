"""Pure subjective readiness and session RPE logic.

No DB access; every time-dependent function takes ``today: date`` explicitly so outputs are
deterministic and straightforward to test. Used by the readiness API, the coach system prompt,
attached activity cards, and Deep Dive prompts.
"""

from datetime import date, timedelta
import statistics
from typing import Optional

from .dates import fmt_day

# ── Scale labels & validation bounds ───────────────────────────────────────────

SLEEP_LABELS: dict[int, str] = {
    1: "Poor",
    2: "Fair",
    3: "OK",
    4: "Good",
    5: "Great",
}

SORENESS_LABELS: dict[int, str] = {
    1: "Fresh",
    2: "Mild",
    3: "Moderate",
    4: "Heavy",
    5: "Very sore",
}

RPE_LABELS: dict[int, str] = {
    1: "Very light",
    2: "Easy",
    3: "Light",
    4: "Moderate",
    5: "Moderate+",
    6: "Somewhat hard",
    7: "Hard",
    8: "Very hard",
    9: "Near max",
    10: "Maximal",
}

RATING_MIN, RATING_MAX = 1, 5
RPE_MIN, RPE_MAX = 1.0, 10.0
RHR_MIN, RHR_MAX = 25, 150
HRV_MIN, HRV_MAX = 1.0, 300.0
NOTES_MAX_CHARS = 500
PROMPT_NOTES_MAX_CHARS = 120

BASELINE_DAYS = 28
BASELINE_MIN_SAMPLES = 5
PROMPT_WINDOW_DAYS = 14
ALERT_WINDOW_DAYS = 3

# Screening thresholds for subjective/autonomic deviations from the athlete's 28-day median.
RHR_ELEVATED_DELTA_BPM = 5.0
HRV_DEPRESSED_PCT = -15.0
POOR_SLEEP_MAX = 2
HIGH_SORENESS_MIN = 4


# ── Formatting helpers ─────────────────────────────────────────────────────────


def rpe_short(value: Optional[float]) -> str:
    """Compact RPE for fixed-width training-log columns: ``7``, ``7.5``, ``10``, or ``—``."""
    if value is None:
        return "—"
    rounded = round(float(value), 1)
    return str(int(rounded)) if rounded == int(rounded) else f"{rounded:.1f}"


def format_rpe(value: Optional[float]) -> Optional[str]:
    """Human-readable RPE with scale anchor, e.g. ``7/10 (Hard)``."""
    if value is None:
        return None
    short = rpe_short(value)
    label = RPE_LABELS.get(int(round(float(value))))
    return f"{short}/10 ({label})" if label else f"{short}/10"


def _has_signal(entry: dict) -> bool:
    return (
        entry.get("sleep_quality") is not None
        or entry.get("soreness") is not None
        or entry.get("resting_hr") is not None
        or entry.get("hrv_ms") is not None
        or bool(entry.get("niggle"))
        or bool(entry.get("illness"))
        or bool((entry.get("notes") or "").strip())
    )


def _rhr_comparison(rhr: int, rhr_base: float) -> tuple[int, int]:
    """Compare integer resting HR against rounded 28d median so displayed arithmetic matches."""
    base_int = round(float(rhr_base))
    return int(rhr) - base_int, base_int


def _parse_date(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _flags_list(entry: dict) -> list[str]:
    flags: list[str] = []
    if entry.get("illness"):
        flags.append("illness")
    if entry.get("niggle"):
        flags.append("niggle")
    return flags


def _truncate_note(text: Optional[str], limit: int = PROMPT_NOTES_MAX_CHARS) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


# ── Baselines & alerts ─────────────────────────────────────────────────────────


def compute_baselines(
    entries: list[dict],
    as_of: date,
    lookback_days: int = BASELINE_DAYS,
) -> dict:
    """28-day rolling medians for resting HR and HRV over ``[as_of - (lookback_days - 1), as_of]``.

    A median is returned only once at least ``BASELINE_MIN_SAMPLES`` readings exist in the window,
    so a single noisy day never masquerades as a personal baseline.
    """
    start = as_of - timedelta(days=lookback_days - 1)
    rhrs: list[float] = []
    hrvs: list[float] = []
    for entry in entries:
        d = _parse_date(entry.get("date"))
        if d is None or d < start or d > as_of:
            continue
        if entry.get("resting_hr") is not None:
            rhrs.append(float(entry["resting_hr"]))
        if entry.get("hrv_ms") is not None:
            hrvs.append(float(entry["hrv_ms"]))

    rhr_median = round(statistics.median(rhrs), 1) if len(rhrs) >= BASELINE_MIN_SAMPLES else None
    hrv_median = round(statistics.median(hrvs), 1) if len(hrvs) >= BASELINE_MIN_SAMPLES else None
    return {
        "window_days": lookback_days,
        "min_samples": BASELINE_MIN_SAMPLES,
        "resting_hr_median": rhr_median,
        "resting_hr_count": len(rhrs),
        "hrv_ms_median": hrv_median,
        "hrv_ms_count": len(hrvs),
    }


def compute_readiness_alerts(
    entries: list[dict],
    today: date,
    baselines: Optional[dict] = None,
    alert_days: int = ALERT_WINDOW_DAYS,
) -> list[dict]:
    """Deterministic readiness alerts from the last ``alert_days`` days (inclusive of ``today``)."""
    base = baselines if baselines is not None else compute_baselines(entries, today)
    rhr_base = base.get("resting_hr_median")
    hrv_base = base.get("hrv_ms_median")
    # Allow +1 day past server ``today`` so a UTC server still sees a UTC+ athlete's morning entry.
    max_day = today + timedelta(days=1)
    cutoff = today - timedelta(days=alert_days - 1)

    recent: list[tuple[date, dict]] = []
    for entry in entries:
        d = _parse_date(entry.get("date"))
        if d is not None and cutoff <= d <= max_day:
            recent.append((d, entry))
    recent.sort(key=lambda pair: pair[0], reverse=True)

    alerts: list[dict] = []
    for d, entry in recent:
        day_label = fmt_day(d)
        if entry.get("illness"):
            alerts.append(
                {
                    "kind": "illness",
                    "severity": "warning",
                    "date": d.isoformat(),
                    "text": f"Illness flagged on {day_label}",
                }
            )
        if entry.get("niggle"):
            alerts.append(
                {
                    "kind": "niggle",
                    "severity": "warning",
                    "date": d.isoformat(),
                    "text": f"Niggle flagged on {day_label}",
                }
            )
        rhr = entry.get("resting_hr")
        if rhr is not None and rhr_base is not None:
            delta_int, base_int = _rhr_comparison(rhr, rhr_base)
            if delta_int >= RHR_ELEVATED_DELTA_BPM:
                alerts.append(
                    {
                        "kind": "elevated_rhr",
                        "severity": "warning",
                        "date": d.isoformat(),
                        "text": (
                            f"Resting HR elevated on {day_label}: {rhr} bpm "
                            f"(+{delta_int} vs 28d median {base_int})"
                        ),
                    }
                )
        hrv = entry.get("hrv_ms")
        if hrv is not None and hrv_base is not None and hrv_base > 0:
            pct = (float(hrv) - float(hrv_base)) / float(hrv_base) * 100.0
            if pct <= HRV_DEPRESSED_PCT:
                alerts.append(
                    {
                        "kind": "depressed_hrv",
                        "severity": "warning",
                        "date": d.isoformat(),
                        "text": (
                            f"HRV suppressed on {day_label}: {hrv:g} ms "
                            f"({pct:.0f}% vs 28d median {hrv_base:g})"
                        ),
                    }
                )
        sleep = entry.get("sleep_quality")
        if sleep is not None and sleep <= POOR_SLEEP_MAX:
            alerts.append(
                {
                    "kind": "poor_sleep",
                    "severity": "info",
                    "date": d.isoformat(),
                    "text": f"Low sleep quality on {day_label}: {sleep}/5 ({SLEEP_LABELS.get(sleep, '')})",
                }
            )
        soreness = entry.get("soreness")
        if soreness is not None and soreness >= HIGH_SORENESS_MIN:
            alerts.append(
                {
                    "kind": "high_soreness",
                    "severity": "info",
                    "date": d.isoformat(),
                    "text": (
                        f"High leg soreness on {day_label}: {soreness}/5 "
                        f"({SORENESS_LABELS.get(soreness, '')})"
                    ),
                }
            )

    return alerts


# ── Prompt rendering ───────────────────────────────────────────────────────────


def render_day_readiness(entry: Optional[dict], baselines: Optional[dict] = None) -> str:
    """One-line subjective readiness readout for a single day (Deep Dive / attached activity)."""
    if not entry:
        return ""
    parts: list[str] = []
    sleep = entry.get("sleep_quality")
    if sleep is not None:
        parts.append(f"sleep {sleep}/5 ({SLEEP_LABELS.get(sleep, '?')})")
    soreness = entry.get("soreness")
    if soreness is not None:
        parts.append(f"legs {soreness}/5 ({SORENESS_LABELS.get(soreness, '?')})")
    rhr = entry.get("resting_hr")
    if rhr is not None:
        rhr_base = (baselines or {}).get("resting_hr_median")
        if rhr_base is not None:
            delta_int, base_int = _rhr_comparison(rhr, rhr_base)
            sign = "+" if delta_int >= 0 else ""
            parts.append(f"resting HR {rhr} bpm ({sign}{delta_int} vs 28d median {base_int})")
        else:
            parts.append(f"resting HR {rhr} bpm")
    hrv = entry.get("hrv_ms")
    if hrv is not None:
        hrv_base = (baselines or {}).get("hrv_ms_median")
        if hrv_base is not None and hrv_base > 0:
            pct = (float(hrv) - float(hrv_base)) / float(hrv_base) * 100.0
            sign = "+" if pct >= 0 else ""
            parts.append(f"HRV {hrv:g} ms ({sign}{pct:.0f}% vs 28d median {hrv_base:g})")
        else:
            parts.append(f"HRV {hrv:g} ms")
    flags = _flags_list(entry)
    if flags:
        parts.append("flags: " + ", ".join(flags))
    note = _truncate_note(entry.get("notes"))
    if note:
        parts.append(f'note: "{note}"')
    if not parts:
        return ""
    day_str = fmt_day(entry.get("date"))
    return f"Daily readiness ({day_str}): " + ", ".join(parts)


def render_readiness_for_prompt(
    entries: list[dict],
    today: date,
    window_days: int = PROMPT_WINDOW_DAYS,
) -> str:
    """Compact system-prompt section covering the last ``window_days`` of readiness check-ins.

    Returns ``""`` when no check-ins exist in the window, so athletes who do not log readiness
    pay zero prompt tokens.
    """
    cutoff = today - timedelta(days=window_days - 1)
    max_day = today + timedelta(days=1)
    in_window: list[tuple[date, dict]] = []
    for entry in entries:
        d = _parse_date(entry.get("date"))
        if d is not None and cutoff <= d <= max_day and _has_signal(entry):
            in_window.append((d, entry))
    if not in_window:
        return ""

    in_window.sort(key=lambda pair: pair[0])
    as_of = max(today, in_window[-1][0])
    baselines = compute_baselines(entries, as_of)
    alerts = compute_readiness_alerts(entries, today, baselines=baselines)

    lines = [f"## Daily Readiness & Subjective Check-ins (last {window_days} days)"]
    lines.append(
        "Scales: Sleep 1 (Poor) to 5 (Great); Legs/Soreness 1 (Fresh) to 5 (Very sore). "
        "Use this alongside HR, pace and training load to distinguish poor sleep, heat, "
        "niggles or illness from fitness loss or overreaching."
    )

    base_bits: list[str] = []
    if baselines["resting_hr_median"] is not None:
        base_bits.append(
            f"resting HR {baselines['resting_hr_median']:.0f} bpm "
            f"(n={baselines['resting_hr_count']})"
        )
    if baselines["hrv_ms_median"] is not None:
        base_bits.append(f"HRV {baselines['hrv_ms_median']:g} ms (n={baselines['hrv_ms_count']})")
    if base_bits:
        lines.append("28-day baselines: " + ", ".join(base_bits) + ".")

    if alerts:
        lines.append("Recent readiness flags:")
        for alert in alerts:
            lines.append(f"  - {alert['text']}")

    lines.append("")
    lines.append(
        "DATE           | SLEEP      | LEGS/SORENESS   | RHR  | HRV   | FLAGS          | NOTES"
    )
    lines.append("-" * 96)
    for d, entry in in_window:
        sleep = entry.get("sleep_quality")
        sleep_str = f"{sleep}/5 {SLEEP_LABELS.get(sleep, '')}" if sleep is not None else "—"
        soreness = entry.get("soreness")
        sore_str = (
            f"{soreness}/5 {SORENESS_LABELS.get(soreness, '')}" if soreness is not None else "—"
        )
        rhr_str = str(entry["resting_hr"]) if entry.get("resting_hr") is not None else "—"
        hrv_str = f"{entry['hrv_ms']:g}" if entry.get("hrv_ms") is not None else "—"
        flags_str = ",".join(_flags_list(entry)) or "—"
        note_str = _truncate_note(entry.get("notes")) or "—"
        lines.append(
            f"{fmt_day(d):14s} | {sleep_str:10s} | {sore_str:15s} | "
            f"{rhr_str:>4s} | {hrv_str:>5s} | {flags_str:14s} | {note_str}"
        )

    return "\n".join(lines)
