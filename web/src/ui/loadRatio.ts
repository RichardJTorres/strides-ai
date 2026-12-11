export interface LoadRatioThresholds {
  acwr_low: number;
  acwr_high: number;
}

export const DEFAULT_LOAD_RATIO_THRESHOLDS: LoadRatioThresholds = {
  acwr_low: 0.8,
  acwr_high: 1.3,
};

export type LoadRatioZoneKey = "low" | "optimal" | "high";

export const LOAD_RATIO_ZONE_LABELS: Record<LoadRatioZoneKey, string> = {
  low: "Fresh",
  optimal: "Optimal",
  high: "High fatigue",
};

export interface LoadRatioBarLayout {
  min: number;
  max: number;
  low: number;
  high: number;
  /** Left-edge % of the optimal band (= width % of the low/fresh band). */
  lowPct: number;
  /** Right-edge % of the optimal band. */
  highPct: number;
  /** Width % of the optimal band. */
  optimalWidthPct: number;
  /** Width % of the high-fatigue band. */
  highWidthPct: number;
  /** Clamped marker position in [0, 100]%. */
  markerPct: number;
  /** Set when the ratio falls outside [min, max] and is pinned to an edge. */
  clamped: "low" | "high" | null;
  zone: LoadRatioZoneKey;
  zoneLabel: string;
}

function round1(n: number): number {
  return Math.round(n * 10) / 10;
}

/**
 * Compute visual track geometry and marker position for the ATL/CTL training load ratio bar.
 *
 * Uses a fixed window anchored to the thresholds (default 0.4–1.8 for 0.8–1.3) so the green
 * optimal zone stays in a consistent central position across days and views.
 */
export function computeLoadRatioBar(
  ratio: number | null | undefined,
  thresholds?: Partial<LoadRatioThresholds> | null,
): LoadRatioBarLayout | null {
  if (ratio == null || !Number.isFinite(ratio)) return null;

  const rawLow = thresholds?.acwr_low;
  const rawHigh = thresholds?.acwr_high;
  const validThresholds =
    typeof rawLow === "number" &&
    typeof rawHigh === "number" &&
    Number.isFinite(rawLow) &&
    Number.isFinite(rawHigh) &&
    rawHigh > rawLow &&
    rawLow > 0;

  const low = validThresholds ? rawLow : DEFAULT_LOAD_RATIO_THRESHOLDS.acwr_low;
  const high = validThresholds ? rawHigh : DEFAULT_LOAD_RATIO_THRESHOLDS.acwr_high;

  const min = Math.max(0, round1(low - 0.4));
  const max = round1(high + 0.5);
  const span = max - min;

  const lowPct = ((low - min) / span) * 100;
  const highPct = ((high - min) / span) * 100;
  const optimalWidthPct = highPct - lowPct;
  const highWidthPct = 100 - highPct;

  const rawPct = ((ratio - min) / span) * 100;
  const markerPct = Math.max(0, Math.min(100, rawPct));
  const clamped: "low" | "high" | null = ratio < min ? "low" : ratio > max ? "high" : null;

  const zone: LoadRatioZoneKey =
    ratio < low ? "low" : ratio > high ? "high" : "optimal";
  const zoneLabel = LOAD_RATIO_ZONE_LABELS[zone];

  return {
    min,
    max,
    low,
    high,
    lowPct,
    highPct,
    optimalWidthPct,
    highWidthPct,
    markerPct,
    clamped,
    zone,
    zoneLabel,
  };
}
