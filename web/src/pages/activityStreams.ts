// Pure helpers for shaping downsampled SI activity streams for Recharts.
// Kept free of runtime imports so web/activityStreams.test.mjs can test it directly.

export type StreamChannel = "pace" | "speed" | "hr" | "watts" | "altitude" | "cadence";

export type StreamQuantity = "distance" | "elevation" | "pace" | "speed";

export type StreamConverter = (
  value: number | null | undefined,
  quantity: StreamQuantity,
) => number | null;

export interface StreamPoint {
  time_s: number;
  distance_m: number | null;
  velocity_m_s: number | null;
  pace_s_per_km: number | null;
  hr: number | null;
  altitude_m: number | null;
  cadence: number | null;
  watts: number | null;
}

export interface ActivityStreamsResponse {
  activity_id: number;
  available: boolean;
  cached: boolean;
  no_streams: boolean;
  is_run: boolean;
  sample_count: number;
  channels: StreamChannel[];
  points: StreamPoint[];
}

export interface ChartStreamRow {
  time_s: number;
  distance: number | null;
  pace: number | null;
  speed: number | null;
  hr: number | null;
  watts: number | null;
  altitude: number | null;
  cadence: number | null;
}

// Ignore stalled/walking spikes slower than 20:00/km when plotting run pace so the Y axis stays legible.
const MAX_PLOTTABLE_PACE_S_PER_KM = 1200;

/** Format elapsed seconds as `m:ss` or `h:mm:ss`. */
export function formatElapsed(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

/** Pick sensible initial active channels: primary output (pace/watts/speed), HR, and altitude backdrop. */
export function defaultActiveChannels(channels: StreamChannel[]): StreamChannel[] {
  const avail = new Set(channels);
  const active: StreamChannel[] = [];
  if (avail.has("pace")) active.push("pace");
  else if (avail.has("watts")) active.push("watts");
  else if (avail.has("speed")) active.push("speed");

  if (avail.has("hr")) active.push("hr");
  if (avail.has("altitude")) active.push("altitude");

  if (active.length === 0 && channels.length > 0) active.push(channels[0]);
  return active;
}

/** Convert canonical SI stream points into display units using the caller's unit converter. */
export function shapeStreamPoints(
  points: StreamPoint[],
  convertValue: StreamConverter,
): ChartStreamRow[] {
  return points.map((p) => {
    const rawPace =
      p.pace_s_per_km != null && p.pace_s_per_km <= MAX_PLOTTABLE_PACE_S_PER_KM
        ? convertValue(p.pace_s_per_km, "pace")
        : null;
    const rawSpeed = p.velocity_m_s != null ? convertValue(p.velocity_m_s, "speed") : null;
    const rawAlt = p.altitude_m != null ? convertValue(p.altitude_m, "elevation") : null;
    const rawDist = p.distance_m != null ? convertValue(p.distance_m, "distance") : null;

    return {
      time_s: p.time_s,
      distance: rawDist != null ? Number(rawDist.toFixed(2)) : null,
      pace: rawPace != null ? Number(rawPace.toFixed(1)) : null,
      speed: rawSpeed != null ? Number(rawSpeed.toFixed(1)) : null,
      hr: p.hr,
      watts: p.watts,
      altitude: rawAlt != null ? Math.round(rawAlt) : null,
      cadence: p.cadence,
    };
  });
}
