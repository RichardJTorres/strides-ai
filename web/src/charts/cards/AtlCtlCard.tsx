import { useState } from "react";
import TimeSeriesLineCard from "../TimeSeriesLineCard";
import ChartCard from "../ChartCard";
import { filterDatasetByRange } from "../dateFilter";
import type { AtlCtlDataset, LoadContext } from "../api";
import { LifetimeUnavailable, EmptyInRange } from "./EmptyState";
import LoadRatioBar from "../../ui/LoadRatioBar";
import { LOAD_RATIO_ZONE_LABELS } from "../../ui/loadRatio";

interface Props {
  dataset: AtlCtlDataset;
  since: string | null;
  until: string | null;
  isAllTime: boolean;
  /** Thresholds + calendar projection from the backend; defaults keep the card usable without. */
  loadContext?: LoadContext;
}

const DEFAULT_THRESHOLDS = { acwr_low: 0.8, acwr_high: 1.3 };

function ratioZone(
  ratio: number,
  t: { acwr_low: number; acwr_high: number } = DEFAULT_THRESHOLDS,
): { label: string; color: string } {
  if (ratio > t.acwr_high) return { label: `⚠ ${LOAD_RATIO_ZONE_LABELS.high}`, color: "#ef4444" };
  if (ratio < t.acwr_low) return { label: `↓ ${LOAD_RATIO_ZONE_LABELS.low}`, color: "#9ca3af" };
  return { label: `✓ ${LOAD_RATIO_ZONE_LABELS.optimal}`, color: "#22c55e" };
}

function ATLTooltip({
  active,
  payload,
  label,
  ul,
  th,
}: {
  active?: boolean;
  payload?: { dataKey: string; value: number }[];
  label?: string;
  ul: string;
  th: { acwr_low: number; acwr_high: number };
}) {
  if (!active || !payload?.length) return null;
  const get = (key: string) =>
    (payload.find((p) => p.dataKey === key) ?? payload.find((p) => p.dataKey === `${key}_proj`))?.value;
  const atl = get("atl");
  const ctl = get("ctl");
  const ratio = get("ratio");

  const zone = ratio != null ? ratioZone(ratio, th).label : "";

  return (
    <div className="bg-gray-800 border border-gray-700 rounded-md p-2.5 text-xs shadow-lg leading-5">
      <p className="text-gray-300 font-medium mb-1">{label}</p>
      {atl != null && (
        <p style={{ color: "#ef4444" }}>
          ATL: {atl.toFixed(2)} {ul}/day
        </p>
      )}
      {ctl != null && (
        <p style={{ color: "#60a5fa" }}>
          CTL: {ctl.toFixed(2)} {ul}/day
        </p>
      )}
      {ratio != null && (
        <p style={{ color: "#a78bfa" }}>
          Ratio: {ratio.toFixed(2)} — {zone}
        </p>
      )}
    </div>
  );
}

export default function AtlCtlCard({ dataset, since, until, isAllTime, loadContext }: Props) {
  const [showPlanned, setShowPlanned] = useState(false);
  if (!dataset.available) {
    return (
      <ChartCard title={dataset.title}>
        <LifetimeUnavailable dataset={dataset} />
      </ChartCard>
    );
  }

  const filtered = filterDatasetByRange(dataset, since, until) as AtlCtlDataset;
  const data = isAllTime ? filtered.data.slice(-365) : filtered.data;
  if (data.length === 0) {
    return (
      <ChartCard title={dataset.title}>
        <EmptyInRange />
      </ChartCard>
    );
  }

  // Load is hours of moving time per day (strides_ai/analytics/cardio.py LOAD_UNIT).
  const ul = dataset.unit ?? "h";
  const th = loadContext?.thresholds ?? DEFAULT_THRESHOLDS;

  // Planned workouts on the calendar extend ATL/CTL forward as dashed lines. The last actual
  // point seeds the projected series so the two lines join. Only shown when the selected range
  // reaches today (a past-only filter has nothing to project from).
  const projection = loadContext?.projection ?? [];
  // `data` is already range-filtered, so compare the range end with the unfiltered series end
  // (today): a past-only range such as "Last Month" must not get a projection tacked on.
  const seriesEnd = dataset.data[dataset.data.length - 1].date;
  const hasProjection = projection.length > 0 && (until === null || until >= seriesEnd);
  const showProjection = showPlanned && hasProjection;
  const lastActual = data[data.length - 1];
  const chartData: Record<string, unknown>[] = data.map((d) =>
    showProjection && d === lastActual
      ? { ...d, atl_proj: d.atl, ctl_proj: d.ctl, ratio_proj: d.ratio }
      : { ...d },
  );
  if (showProjection) {
    for (const p of projection) {
      chartData.push({ date: p.date, atl_proj: p.atl, ctl_proj: p.ctl, ratio_proj: p.ratio });
    }
  }
  const ratioMax = Math.max(
    2.5,
    ...data.map((d) => d.ratio ?? 0),
    ...(showProjection ? projection.map((p) => p.ratio ?? 0) : []),
  );
  const ratioMaxRounded = Math.ceil(ratioMax * 10) / 10;

  // Most recent point in the currently-displayed (filtered) series — shown as a persistent
  // stats row so the current load is visible without hovering the chart.
  const latest = data[data.length - 1];
  const latestZone = latest.ratio != null ? ratioZone(latest.ratio, th) : null;

  const statsRow = (
    <div className="flex flex-wrap gap-5">
      <div>
        <div className="text-[10px] text-gray-500 uppercase tracking-wider">ATL (7d)</div>
        <div className="text-lg font-semibold" style={{ color: "#ef4444" }}>
          {latest.atl.toFixed(1)} <span className="text-xs text-gray-500">{ul}/d</span>
        </div>
      </div>
      <div>
        <div className="text-[10px] text-gray-500 uppercase tracking-wider">CTL (42d)</div>
        <div className="text-lg font-semibold" style={{ color: "#60a5fa" }}>
          {latest.ctl.toFixed(1)} <span className="text-xs text-gray-500">{ul}/d</span>
        </div>
      </div>
      {latestZone && (
        <div className="min-w-[160px] flex-1 max-w-[240px]">
          <div className="flex items-baseline justify-between gap-2">
            <div className="text-[10px] text-gray-500 uppercase tracking-wider">ATL/CTL Ratio</div>
            <div className="text-xs font-medium" style={{ color: latestZone.color }}>
              {latestZone.label}
            </div>
          </div>
          <div className="text-lg font-semibold tabular-nums leading-tight" style={{ color: "#a78bfa" }}>
            {latest.ratio!.toFixed(2)}
          </div>
          <LoadRatioBar ratio={latest.ratio} thresholds={th} showLabels showValue className="mt-1" />
        </div>
      )}
      {hasProjection && (
        <label className="ml-auto flex items-center gap-1.5 self-start text-xs text-gray-400 cursor-pointer">
          <input
            type="checkbox"
            checked={showPlanned}
            onChange={(e) => setShowPlanned(e.target.checked)}
          />
          Show planned
        </label>
      )}
    </div>
  );

  return (
    <TimeSeriesLineCard
      title={dataset.title}
      statsRow={statsRow}
      subtitle={
        <>
          Load = moving time · ATL = 7-day EWA · CTL = 42-day EWA · Ratio zones:{" "}
          <span className="text-green-400">optimal {th.acwr_low}–{th.acwr_high}</span>
          {" · "}
          <span className="text-red-400">high fatigue &gt;{th.acwr_high}</span>
          {" · "}
          <span className="text-gray-400">fresh &lt;{th.acwr_low}</span>
          {showProjection && " · dashed = projected from planned workouts"}
        </>
      }
      data={chartData}
      xKey="date"
      series={[
        { key: "atl", label: "ATL (7d)", color: "#ef4444", yAxisId: "load" },
        { key: "ctl", label: "CTL (42d)", color: "#60a5fa", yAxisId: "load" },
        { key: "ratio", label: "ATL/CTL", color: "#a78bfa", yAxisId: "ratio", dashed: true },
        ...(showProjection
          ? [
              { key: "atl_proj", label: "ATL (planned)", color: "#ef4444", yAxisId: "load", dashed: true, strokeWidth: 1 },
              { key: "ctl_proj", label: "CTL (planned)", color: "#60a5fa", yAxisId: "load", dashed: true, strokeWidth: 1 },
              { key: "ratio_proj", label: "ATL/CTL (planned)", color: "#a78bfa", yAxisId: "ratio", dashed: true, strokeWidth: 1 },
            ]
          : []),
      ]}
      yAxes={[
        { id: "load", tickFormatter: (v) => v.toFixed(1), label: `${ul}/d` },
        { id: "ratio", orientation: "right", domain: [0, ratioMaxRounded], width: 36, label: "ratio" },
      ]}
      referenceAreas={[
        { yAxisId: "ratio", y1: th.acwr_low, y2: th.acwr_high, fill: "#22c55e" },
        { yAxisId: "ratio", y1: th.acwr_high, y2: ratioMaxRounded, fill: "#ef4444" },
        { yAxisId: "ratio", y1: 0, y2: th.acwr_low, fill: "#6b7280" },
      ]}
      customTooltip={<ATLTooltip ul={ul} th={th} />}
      height={300}
      rightMargin={52}
    />
  );
}
