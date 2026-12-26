import { useRef, useState } from "react";
import {
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import ChartCard from "../../charts/ChartCard";
import { AXIS_LINE, GRID_COLOR, TICK_STYLE, TOOLTIP_STYLE } from "../../charts/tokens";
import { hrefFor, navigate } from "../../nav";
import { PENDING_CHAT_DRAFT_KEY } from "../chatActivityHandoff";
import { useUnits } from "../../UnitsContext";
import { useApi } from "../../ui/api";
import Button from "../../ui/Button";
import { formatDate } from "../../ui/format";
import { ErrorState } from "../../ui/states";
import {
  coachDraft,
  shapeRaceWeeks,
  type DemandMetric,
  type RaceResponse,
  type ShapedRaceWeekRow,
} from "./analyticsData";

const ACTUAL_COLOR = "#22d3ee";
const PARTIAL_COLOR = "#38bdf8";
const BASELINE_COLOR = "#f59e0b";

function draftToCoach(question: string, summary: string) {
  try {
    sessionStorage.setItem(PENDING_CHAT_DRAFT_KEY, coachDraft(question, summary));
  } catch {
    /* best-effort handoff */
  }
  navigate("chat");
}

function DemandRow({ label, metric }: { label: string; metric: DemandMetric }) {
  const barPct = metric.pct != null ? Math.min(100, Math.max(0, metric.pct)) : 0;
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
        <span className="text-gray-300 font-medium">{label}</span>
        {metric.pct != null ? (
          <span className="text-gray-100 tabular-nums">
            <strong>{metric.done_formatted}</strong> of {metric.race_formatted}{" "}
            <span className="text-cyan-400 font-semibold">({metric.pct}%)</span>
          </span>
        ) : (
          <span className="text-gray-500 text-xs">{metric.missing_reason ?? "Unavailable"}</span>
        )}
      </div>

      <div className="h-2.5 w-full rounded-full bg-gray-800 overflow-hidden">
        {metric.pct != null && (
          <div
            className="h-full rounded-full bg-cyan-400/90 transition-all"
            style={{ width: `${barPct}%` }}
          />
        )}
      </div>

      {metric.done_session && (
        <div className="text-xs text-gray-500">
          Best in build:{" "}
          <a
            href={hrefFor("activities", metric.done_session.activity_id)}
            className="text-gray-300 underline hover:text-white"
          >
            {metric.done_session.name}
          </a>{" "}
          ({formatDate(metric.done_session.date, "short")})
        </div>
      )}
    </div>
  );
}

function BuildTip({
  active,
  payload,
  baselineTitle,
}: {
  active?: boolean;
  payload?: { payload?: ShapedRaceWeekRow }[];
  baselineTitle?: string;
}) {
  if (!active || !payload?.length || !payload[0].payload) return null;
  const row = payload[0].payload;
  return (
    <div style={TOOLTIP_STYLE} className="px-3 py-2 space-y-0.5">
      <div className="text-gray-400">
        {row.label} · week of {formatDate(row.weekStart, "short")}
      </div>
      {row.status === "not_synced" && (
        <div className="text-amber-400">Not synced (no data yet)</div>
      )}
      {row.actual != null && (
        <div className="text-cyan-300 tabular-nums">
          This build: {row.actual.toFixed(1)} h
          {row.status === "partial" ? " (partial week)" : ""}
        </div>
      )}
      {row.planned != null && (
        <div className="text-cyan-200/80 tabular-nums">
          Planned remaining: {row.planned.toFixed(1)} h
        </div>
      )}
      {row.baseline != null && baselineTitle && (
        <div className="text-amber-300 tabular-nums">
          {baselineTitle}: {row.baseline.toFixed(1)} h
        </div>
      )}
    </div>
  );
}

interface Props {
  mode: string;
  reloadNonce: number;
}

export default function RaceTab({ mode, reloadNonce }: Props) {
  const { system } = useUnits();
  const [entryId, setEntryId] = useState<number | null>(null);
  const [baselineId, setBaselineId] = useState<number | null>(null);

  const params = new URLSearchParams({ mode, _u: system, _r: String(reloadNonce) });
  if (entryId != null) params.set("entry_id", String(entryId));
  if (baselineId != null) params.set("baseline_id", String(baselineId));

  const { data: fresh, loading, error, reload } = useApi<RaceResponse>(
    `/api/analytics/race?${params.toString()}`,
  );

  // Retain the last loaded race build while refetching on selector/sync changes so the section
  // does not collapse and jump scroll position. Reset if mode changes.
  const lastRef = useRef<{ mode: string; data: RaceResponse } | null>(null);
  if (fresh) lastRef.current = { mode, data: fresh };
  const data = fresh ?? (loading && lastRef.current?.mode === mode ? lastRef.current.data : null);

  if (error) return <ErrorState message={`Couldn't load race build: ${error}`} onRetry={reload} />;
  if (!data || !data.selected_race) return null;

  const race = data.selected_race;
  const baseline = data.selected_baseline;
  const chartRows = shapeRaceWeeks(data.weeks);
  const question = `Am I on track for ${race.title}?`;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-gray-100">{question}</h3>
          <p className="text-xs text-gray-400 mt-0.5">
            {formatDate(race.date, "long")}
            {data.days_to_race != null && data.days_to_race >= 0
              ? data.days_to_race === 0
                ? " · race day"
                : ` · ${data.days_to_race} ${data.days_to_race === 1 ? "day" : "days"} away`
              : ""}
            {race.distance_formatted ? ` · ${race.distance_formatted}` : ""}
            {race.elevation_formatted ? ` · ${race.elevation_formatted} climb` : ""}
          </p>
        </div>

        <div className="flex flex-wrap gap-2 text-xs">
          {data.race_options.length > 0 && (
            <label className="flex items-center gap-1.5 text-gray-400">
              <span>Target</span>
              <select
                aria-label="Target race or event"
                value={race.entry_id}
                onChange={(e) => {
                  setEntryId(Number(e.target.value));
                  setBaselineId(null);
                }}
                className="bg-gray-800 border border-gray-700 text-gray-100 rounded-md px-2.5 py-1 focus:outline-none focus:border-gray-500"
              >
                {data.race_options.map((r) => (
                  <option key={r.entry_id} value={r.entry_id}>
                    {r.title} ({formatDate(r.date, "short")})
                  </option>
                ))}
              </select>
            </label>
          )}

          {data.baseline_options.length > 0 && (
            <label className="flex items-center gap-1.5 text-gray-400">
              <span>Compare vs</span>
              <select
                aria-label="Past race build comparison"
                value={baseline ? baseline.entry_id : 0}
                onChange={(e) => setBaselineId(Number(e.target.value))}
                className="bg-gray-800 border border-gray-700 text-gray-100 rounded-md px-2.5 py-1 focus:outline-none focus:border-gray-500"
              >
                <option value={0}>No comparison</option>
                {data.baseline_options.map((b) => (
                  <option key={b.entry_id} value={b.entry_id}>
                    {b.title} ({formatDate(b.date, "long")})
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </div>

      {/* Section 1: Race demand vs longest done */}
      {data.demand && (
        <ChartCard
          title="Race demand vs what you've done in this build"
          subtitle="Longest single session and biggest single-session climb since T-24 Monday"
          badge={
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto"
              onClick={() => draftToCoach(question, data.demand!.sentence)}
            >
              Ask coach about this
            </Button>
          }
        >
          <p className="text-sm text-gray-100 leading-relaxed mb-4">{data.demand.sentence}</p>

          <div className="space-y-4">
            <DemandRow label="Single-session distance" metric={data.demand.distance} />
            <DemandRow label="Single-session climbing" metric={data.demand.elevation} />
          </div>

          {data.demand.biggest_planned && (
            <div className="mt-4 pt-3 border-t border-gray-800 text-xs text-gray-300 flex flex-wrap items-center gap-1.5">
              <span className="text-gray-500">Biggest still planned:</span>
              <a
                href={hrefFor("calendar", data.demand.biggest_planned.date)}
                className="underline hover:text-white"
              >
                {data.demand.biggest_planned.distance_formatted} {data.demand.biggest_planned.workout_type} on{" "}
                {formatDate(data.demand.biggest_planned.date, "short")}
              </a>
              {data.demand.biggest_planned.elevation_formatted && (
                <span className="text-gray-500">
                  ({data.demand.biggest_planned.elevation_formatted} climb)
                </span>
              )}
            </div>
          )}
        </ChartCard>
      )}

      {/* Section 2: Weekly hours vs past build */}
      <ChartCard
        title="Weekly hours by weeks to race"
        subtitle={
          baseline
            ? `This build (bars, planned weeks outlined) vs ${baseline.title} build (line)`
            : "Weekly hours from T-24 to race week (planned weeks outlined)"
        }
        badge={
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto"
            onClick={() =>
              draftToCoach(
                question,
                [data.demand?.sentence, data.comparison?.sentence].filter(Boolean).join(" "),
              )
            }
          >
            Ask coach about this
          </Button>
        }
      >
        {data.comparison && (
          <p className="text-sm text-gray-100 leading-relaxed mb-3">{data.comparison.sentence}</p>
        )}

        <div className="flex flex-wrap items-center gap-4 text-xs text-gray-400 mb-2">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: ACTUAL_COLOR }} />
            Logged hours
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span
              className="h-2.5 w-2.5 rounded-sm border border-dashed border-cyan-400 bg-cyan-400/15"
            />
            Planned remaining
          </span>
          {baseline && (
            <span className="inline-flex items-center gap-1.5">
              <span
                className="h-0.5 w-4 inline-block"
                style={{ backgroundColor: BASELINE_COLOR }}
              />
              {baseline.title}
            </span>
          )}
        </div>

        <ResponsiveContainer width="100%" height={240}>
          <ComposedChart data={chartRows} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" stroke={GRID_COLOR} vertical={false} />
            <XAxis
              dataKey="label"
              tick={TICK_STYLE}
              axisLine={AXIS_LINE}
              tickLine={false}
              interval={1}
              minTickGap={16}
            />
            <YAxis
              tick={TICK_STYLE}
              axisLine={AXIS_LINE}
              tickLine={false}
              width={44}
              tickFormatter={(v) => `${v}h`}
            />
            <Tooltip
              content={<BuildTip baselineTitle={baseline?.title} />}
              cursor={{ fill: "#374151", opacity: 0.35 }}
            />
            <Bar dataKey="actual" stackId="build" maxBarSize={16} radius={[3, 3, 0, 0]}>
              {chartRows.map((r) => (
                <Cell
                  key={r.weekStart}
                  fill={r.status === "partial" ? PARTIAL_COLOR : ACTUAL_COLOR}
                  fillOpacity={r.status === "partial" ? 0.55 : 0.85}
                />
              ))}
            </Bar>
            <Bar
              dataKey="planned"
              stackId="build"
              maxBarSize={16}
              radius={[3, 3, 0, 0]}
              fill={ACTUAL_COLOR}
              fillOpacity={0.14}
              stroke={ACTUAL_COLOR}
              strokeDasharray="3 2"
              strokeWidth={1.5}
            />
            {baseline && (
              <Line
                type="monotone"
                dataKey="baseline"
                stroke={BASELINE_COLOR}
                strokeWidth={2}
                dot={false}
                connectNulls={false}
              />
            )}
          </ComposedChart>
        </ResponsiveContainer>

        {data.unscored_planned.length > 0 && (
          <p className="mt-3 text-xs text-gray-500">
            {data.unscored_planned.length} planned entr
            {data.unscored_planned.length === 1 ? "y has" : "ies have"} no duration set and{" "}
            {data.unscored_planned.length === 1 ? "is" : "are"} not in weekly totals:{" "}
            {data.unscored_planned.map((u, idx) => (
              <span key={`${u.entry_id}-${u.date}`}>
                {idx > 0 && ", "}
                <a href={hrefFor("calendar", u.date)} className="underline hover:text-gray-300">
                  {u.label} ({formatDate(u.date, "short")})
                </a>
              </span>
            ))}
            .
          </p>
        )}

        <details className="mt-3 text-xs text-gray-500">
          <summary className="cursor-pointer hover:text-gray-300 select-none">
            How this is calculated
          </summary>
          <p className="mt-1.5 leading-relaxed text-gray-400">{data.methodology}</p>
        </details>
      </ChartCard>
    </div>
  );
}
