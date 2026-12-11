import {
  computeLoadRatioBar,
  type LoadRatioThresholds,
  type LoadRatioZoneKey,
} from "./loadRatio";

interface Props {
  ratio: number | null | undefined;
  thresholds?: Partial<LoadRatioThresholds> | null;
  /** Render a slimmer inline track without threshold tick labels. */
  compact?: boolean;
  /** Show threshold tick labels (e.g. 0.8 / 1.3) aligned to the optimal band edges. */
  showLabels?: boolean;
  /** Pin the current ratio value directly above the bar marker. */
  showValue?: boolean;
  className?: string;
}

const MARKER_RING: Record<LoadRatioZoneKey, string> = {
  low: "bg-gray-200 ring-gray-900",
  optimal: "bg-white ring-gray-900 shadow-[0_0_8px_rgba(74,222,128,0.85)]",
  high: "bg-white ring-gray-900 shadow-[0_0_8px_rgba(248,113,113,0.85)]",
};

const CALLOUT_STYLE: Record<LoadRatioZoneKey, string> = {
  low: "bg-gray-800 text-gray-200 border-gray-600/80",
  optimal: "bg-green-950/90 text-green-300 border-green-500/50",
  high: "bg-red-950/90 text-red-300 border-red-500/50",
};

/**
 * Visual range gauge for the ATL/CTL training load ratio.
 * Shows Fresh (< low), Optimal (green band, low–high), and High fatigue (> high),
 * with a high-contrast marker indicating where the athlete currently sits.
 */
export default function LoadRatioBar({
  ratio,
  thresholds,
  compact = false,
  showLabels = false,
  showValue = false,
  className = "",
}: Props) {
  const layout = computeLoadRatioBar(ratio, thresholds);
  if (!layout || ratio == null) return null;

  const { low, high, min, max, lowPct, highPct, optimalWidthPct, highWidthPct, markerPct, zone, zoneLabel } =
    layout;

  const title = `Training load ratio: ${ratio.toFixed(2)} (${zoneLabel}) · Optimal ${low}–${high}`;
  const clampedValueNow = Math.min(max, Math.max(min, Number(ratio.toFixed(2))));
  const trackHeight = compact ? "h-1.5" : "h-2";
  const markerSize = compact ? "h-2.5 w-2.5 ring-[1.5px]" : "h-3 w-3 ring-2";
  const insetX = compact ? "px-1.5" : "px-2";

  return (
    <div
      className={className}
      role="meter"
      aria-label="Training load ratio"
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={clampedValueNow}
      aria-valuetext={`${ratio.toFixed(2)}, ${zoneLabel} (optimal ${low} to ${high})`}
      title={title}
    >
      <div className={insetX}>
        {showValue && !compact && (
          <div className="relative h-5 mb-0.5 select-none" aria-hidden="true">
            <span
              className={`absolute bottom-0 -translate-x-1/2 rounded px-1.5 py-0.5 text-[10px] font-semibold leading-none tabular-nums border shadow-sm transition-[left] duration-300 motion-reduce:transition-none ${CALLOUT_STYLE[zone]}`}
              style={{ left: `clamp(14%, ${markerPct}%, 86%)` }}
            >
              {ratio.toFixed(2)}
            </span>
          </div>
        )}
        <div className="relative flex items-center py-1">
          {/* Segmented range track */}
          <div className={`w-full ${trackHeight} rounded-full overflow-hidden flex bg-gray-800`}>
            {/* Fresh (< acwr_low) */}
            <div
              className="h-full bg-slate-600/75"
              style={{ width: `${lowPct}%` }}
            />
            {/* Optimal (acwr_low – acwr_high) */}
            <div
              className="h-full bg-gradient-to-r from-emerald-500/85 via-green-500/90 to-emerald-500/85 border-x border-gray-950/60"
              style={{ width: `${optimalWidthPct}%` }}
            />
            {/* High fatigue (> acwr_high) */}
            <div
              className="h-full bg-gradient-to-r from-amber-500/80 via-red-500/85 to-red-600/90"
              style={{ width: `${highWidthPct}%` }}
            />
          </div>

          {/* Current position marker */}
          <span
            className={`pointer-events-none absolute top-1/2 -translate-y-1/2 -translate-x-1/2 rounded-full ${markerSize} ${MARKER_RING[zone]} transition-[left] duration-300 motion-reduce:transition-none`}
            style={{ left: `${markerPct}%` }}
          />
        </div>

        {showLabels && !compact && (
          <div className="relative h-3.5 mt-0.5 text-[10px] leading-none tabular-nums text-gray-400 select-none">
            <span className="absolute left-0">{min.toFixed(1)}</span>
            <span
              className="absolute -translate-x-1/2 text-green-400/90 font-medium"
              style={{ left: `${lowPct}%` }}
            >
              {low.toFixed(1)}
            </span>
            <span
              className="absolute -translate-x-1/2 text-green-400/90 font-medium"
              style={{ left: `${highPct}%` }}
            >
              {high.toFixed(1)}
            </span>
            <span className="absolute right-0">{max.toFixed(1)}+</span>
          </div>
        )}
      </div>
    </div>
  );
}
