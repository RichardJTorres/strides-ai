"""Pure stream compression, downsampling and local best-effort computation.

No DB or HTTP access. Everything here operates on plain Strava stream dicts
(``{stream_name: [values...]}``) in canonical SI units.
"""

import json
import statistics
import zlib
from typing import Any

# Standard running best-effort distances: (key, distance_m, display_label).
# Ordered shortest to longest so Progress renders them predictably.
BEST_EFFORT_DISTANCES: tuple[tuple[str, float, str], ...] = (
    ("1k", 1000.0, "Fastest 1K"),
    ("1mi", 1609.344, "Fastest 1 mile"),
    ("5k", 5000.0, "Fastest 5K"),
    ("10k", 10000.0, "Fastest 10K"),
    ("hm", 21097.5, "Fastest Half Marathon"),
)

# Reject physically impossible running speeds caused by GPS teleports (~7.5 m/s is WR 1K).
MAX_RUN_BEST_EFFORT_SPEED_M_S = 10.5
MAX_SEGMENT_SPEED_M_S = 15.0
MOVING_VELOCITY_THRESHOLD_M_S = 0.5


def compress_streams(streams: dict[str, list]) -> bytes:
    """Serialize and zlib-compress a streams dict for compact SQLite storage."""
    raw = json.dumps(streams, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return zlib.compress(raw, level=6)


def decompress_streams(blob: bytes) -> dict[str, list]:
    """Decompress a stored stream blob back into a streams dict."""
    raw = zlib.decompress(blob).decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Stored stream payload is not a JSON object")
    return data


def stream_sample_count(streams: dict[str, list]) -> int:
    """Number of samples in a streams dict (length of `time` if present, else longest stream)."""
    time_s = streams.get("time")
    if isinstance(time_s, list) and time_s:
        return len(time_s)
    lengths = [len(v) for v in streams.values() if isinstance(v, list)]
    return max(lengths, default=0)


def _clean_time_distance(time_s: list, distance_m: list) -> tuple[list[float], list[float]] | None:
    """Validate and extract aligned numeric (time, distance) pairs, rejecting GPS glitches."""
    if not time_s or not distance_m or len(time_s) != len(distance_m) or len(time_s) < 2:
        return None

    times: list[float] = []
    dists: list[float] = []
    prev_t: float | None = None
    prev_d: float | None = None

    for raw_t, raw_d in zip(time_s, distance_m):
        if raw_t is None or raw_d is None:
            continue
        t = float(raw_t)
        d = float(raw_d)
        if prev_t is not None and prev_d is not None:
            dt = t - prev_t
            dd = d - prev_d
            if dt < 0 or dd < 0:
                continue
            # A GPS jump (e.g. +200 m in 1 s) corrupts sliding-window distance sums downstream.
            if dt > 0 and (dd / dt) > MAX_SEGMENT_SPEED_M_S:
                return None
            if dt == 0:
                if dd > MAX_SEGMENT_SPEED_M_S:
                    return None
                # Watch lap/auto-pause markers can emit duplicate timestamps with a small delta;
                # collapse onto the same timestamp rather than discarding the entire run's PRs.
                dists[-1] = d
                prev_d = d
                continue
        times.append(t)
        dists.append(d)
        prev_t = t
        prev_d = d

    return (times, dists) if len(times) >= 2 else None


def _fastest_for_distance(
    times: list[float],
    dists: list[float],
    target_m: float,
    max_speed_m_s: float,
) -> float | None:
    """O(N) two-pointer minimum elapsed time to cover `target_m` metres (linear boundary interp)."""
    if dists[-1] - dists[0] < target_m:
        return None

    best_s: float | None = None
    left = 0
    n = len(dists)

    for right in range(1, n):
        d_r = dists[right]
        if d_r - dists[0] < target_m:
            continue
        needed_start_d = d_r - target_m
        while left + 1 < right and dists[left + 1] <= needed_start_d:
            left += 1

        d_l = dists[left]
        d_next = dists[left + 1]
        t_l = times[left]
        t_next = times[left + 1]

        if d_next > d_l:
            frac = (needed_start_d - d_l) / (d_next - d_l)
            start_t = t_l + frac * (t_next - t_l)
        else:
            start_t = t_l

        elapsed = times[right] - start_t
        if elapsed <= 0:
            continue
        if (target_m / elapsed) > max_speed_m_s:
            continue
        if best_s is None or elapsed < best_s:
            best_s = elapsed

    return round(best_s, 1) if best_s is not None else None


def compute_best_efforts(
    streams: dict[str, list],
    max_speed_m_s: float = MAX_RUN_BEST_EFFORT_SPEED_M_S,
) -> dict[str, float]:
    """Compute fastest elapsed seconds for standard distances from (time, distance) streams.

    Returns `{key: seconds}` for every target distance covered by the activity's distance stream.
    Returns `{}` when the stream has no usable `time` + `distance` data or contains GPS teleports.
    """
    cleaned = _clean_time_distance(streams.get("time") or [], streams.get("distance") or [])
    if cleaned is None:
        return {}
    times, dists = cleaned
    total_dist = dists[-1] - dists[0]

    efforts: dict[str, float] = {}
    for key, target_m, _label in BEST_EFFORT_DISTANCES:
        if total_dist < target_m:
            break
        best = _fastest_for_distance(times, dists, target_m, max_speed_m_s)
        if best is not None:
            efforts[key] = best
    return efforts


def _mean_or_none(values: list[float], decimals: int = 1) -> float | None:
    return round(statistics.mean(values), decimals) if values else None


def downsample_streams(
    streams: dict[str, list],
    is_run: bool,
    max_points: int = 300,
) -> dict[str, Any]:
    """Bucket-average raw streams to at most `max_points` points for frontend charting.

    All returned measurements remain in canonical SI units (seconds, metres, m/s, s/km, bpm,
    spm/rpm, watts) so the frontend converts them through `UnitsContext`.
    """
    time_s = streams.get("time") or []
    n = len(time_s)
    if n == 0:
        return {"sample_count": 0, "channels": [], "points": []}

    distance = streams.get("distance")
    hr = streams.get("heartrate")
    velocity = streams.get("velocity_smooth")
    altitude = streams.get("altitude")
    cadence = streams.get("cadence")
    watts = streams.get("watts")

    cadence_mult = 2 if is_run else 1
    bucket_count = min(n, max(1, max_points))
    points: list[dict[str, Any]] = []

    has_velocity = False
    has_hr = False
    has_altitude = False
    has_cadence = False
    has_watts = False

    def slice_vals(arr: list | None, start: int, end: int) -> list:
        if not arr or start >= len(arr):
            return []
        return arr[start : min(end, len(arr))]

    for idx in range(bucket_count):
        start = (idx * n) // bucket_count
        end = ((idx + 1) * n) // bucket_count
        if end <= start:
            continue

        t_bucket = [t for t in time_s[start:end] if t is not None]
        if not t_bucket:
            continue
        t_val = int(round(statistics.mean(t_bucket)))

        dist_vals = [float(d) for d in slice_vals(distance, start, end) if d is not None]
        vel_vals = [
            float(v)
            for v in slice_vals(velocity, start, end)
            if v is not None and float(v) >= MOVING_VELOCITY_THRESHOLD_M_S
        ]
        hr_vals = [float(h) for h in slice_vals(hr, start, end) if h is not None and float(h) > 0]
        alt_vals = [float(a) for a in slice_vals(altitude, start, end) if a is not None]
        cad_vals = [
            float(c) * cadence_mult
            for c in slice_vals(cadence, start, end)
            if c is not None and float(c) > 0
        ]
        watt_vals = [
            float(w) for w in slice_vals(watts, start, end) if w is not None and float(w) >= 0
        ]

        v_mean = _mean_or_none(vel_vals, decimals=2)
        pace_val = round(1000.0 / v_mean, 1) if v_mean and v_mean > 0 else None
        hr_mean = _mean_or_none(hr_vals, decimals=0)
        alt_mean = _mean_or_none(alt_vals, decimals=1)
        cad_mean = _mean_or_none(cad_vals, decimals=0)
        watt_mean = _mean_or_none(watt_vals, decimals=0)
        dist_val = round(dist_vals[-1], 1) if dist_vals else None

        if v_mean is not None:
            has_velocity = True
        if hr_mean is not None:
            has_hr = True
        if alt_mean is not None:
            has_altitude = True
        if cad_mean is not None:
            has_cadence = True
        if watt_mean is not None and watt_mean > 0:
            has_watts = True

        points.append(
            {
                "time_s": t_val,
                "distance_m": dist_val,
                "velocity_m_s": v_mean,
                "pace_s_per_km": pace_val,
                "hr": int(hr_mean) if hr_mean is not None else None,
                "altitude_m": alt_mean,
                "cadence": int(cad_mean) if cad_mean is not None else None,
                "watts": int(watt_mean) if watt_mean is not None else None,
            }
        )

    channels: list[str] = []
    if has_velocity:
        channels.append("pace" if is_run else "speed")
    if has_hr:
        channels.append("hr")
    if has_watts:
        channels.append("watts")
    if has_altitude:
        channels.append("altitude")
    if has_cadence:
        channels.append("cadence")

    return {
        "sample_count": n,
        "channels": channels,
        "points": points,
    }
