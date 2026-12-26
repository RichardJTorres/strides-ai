import { useEffect, useState } from "react";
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
import { AXIS_LINE, fmtWeekDate, GRID_COLOR, TICK_STYLE, TOOLTIP_STYLE } from "../../charts/tokens";
import { navigate } from "../../nav";
import { PENDING_CHAT_DRAFT_KEY } from "../chatActivityHandoff";
import { useUnits } from "../../UnitsContext";
import { unitLabel } from "../../units";
import { useApi } from "../../ui/api";
import Button from "../../ui/Button";
import { formatDate } from "../../ui/format";
import { EmptyState, ErrorState, LoadingState } from "../../ui/states";
import Toggle from "../../ui/Toggle";
import {
  coachDraft,
  shapeHistoryWeeks,
  type CoveragePayload,
  type HistoryResponse,
  type ShapedHistoryRow,
} from "./analyticsData";

const EASY_COLOR = "#4ade80"; // Z1-Z2
const MOD_COLOR = "#facc15"; // Z3
const HARD_COLOR = "#f97316"; // Z4-Z5
const NO_HR_COLOR = "#6b7280"; // No heart rate (never counted as easy)
const CTL_COLOR = "#e2e8f0"; // 42-day average
const LAST_YEAR_COLOR = "#a78bfa"; // Same week last year
const CLIMB_COLOR = "#22d3ee";

const WEEK_OPTIONS = [
  { id: 26, label: "26 weeks" },
  { id: 52, label: "52 weeks" },
];

const METRIC_OPTIONS: { id: "hours" | "climb"; label: string }[] = [
  { id: "hours", label: "Hours" },
  { id: "climb", label: "Climbing" },
];

function draftToCoach(question: string, summary: string) {
  try {
    sessionStorage.setItem(PENDING_CHAT_DRAFT_KEY, coachDraft(question, summary));
  } catch {
    /* best-effort handoff */
  }
  navigate("chat");
}

function HistoryTip({
  active,
  payload,
  metric,
  elevUnit,
}: {
  active?: boolean;
  payload?: { payload?: ShapedHistoryRow }[];
  metric: "hours" | "climb";
  elevUnit: string;
}) {
  if (!active || !payload?.length || !payload[0].payload) return null;
  const row = payload[0].payload;
  return (
    <div style={TOOLTIP_STYLE} className="px-3 py-2 space-y-1">
      <div className="text-gray-400">
        Week of {formatDate(row.weekStart, "long")}
        {row.status === "partial" && " (partial)"}
      </div>
      {row.status === "not_synced" ? (
        <div className="text-amber-400">Not synced</div>
      ) : row.status === "no_data" ? (
        <div className="text-gray-500">Before first activity</div>
      ) : metric === "hours" ? (
        <div className="space-y-0.5 tabular-nums">
          <div className="text-gray-100 font-medium">
            Total: {row.total != null ? `${row.total.toFixed(1)} h` : "—"}
          </div>
          {row.easy != null && row.easy > 0 && (
            <div style={{ color: EASY_COLOR }}>Easy (Z1–Z2): {row.easy.toFixed(1)} h</div>
          )}
          {row.moderate != null && row.moderate > 0 && (
            <div style={{ color: MOD_COLOR }}>Moderate (Z3): {row.moderate.toFixed(1)} h</div>
          )}
          {row.hard != null && row.hard > 0 && (
            <div style={{ color: HARD_COLOR }}>Hard (Z4–Z5): {row.hard.toFixed(1)} h</div>
          )}
          {row.noHr != null && row.noHr > 0 && (
            <div className="text-gray-400">No HR: {row.noHr.toFixed(1)} h</div>
          )}
          {row.ctl != null && (
            <div className="text-slate-200 pt-0.5 border-t border-gray-700">
              42-day avg: {row.ctl.toFixed(1)} h/wk
            </div>
          )}
          {row.lastYear != null && (
            <div style={{ color: LAST_YEAR_COLOR }}>
              Same week last year: {row.lastYear.toFixed(1)} h
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-0.5 tabular-nums">
          <div className="text-cyan-300 font-medium">
            Climbing: {row.climb != null ? `${row.climb.toLocaleString()} ${elevUnit}` : "—"}
          </div>
          {row.lastYearClimb != null && (
            <div style={{ color: LAST_YEAR_COLOR }}>
              Same week last year: {row.lastYearClimb.toLocaleString()} {elevUnit}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

interface Props {
  mode: string;
  reloadNonce: number;
  onCoverage: (c: CoveragePayload) => void;
}

export default function HistoryTab({ mode, reloadNonce, onCoverage }: Props) {
  const { system } = useUnits();
  const [weeks, setWeeks] = useState<number>(26);
  const [metric, setMetric] = useState<"hours" | "climb">("hours");

  const { data, loading, error, reload } = useApi<HistoryResponse>(
    `/api/analytics/history?mode=${encodeURIComponent(mode)}&weeks=${weeks}&_u=${system}&_r=${reloadNonce}`,
  );

  useEffect(() => {
    if (data?.coverage) onCoverage(data.coverage);
  }, [data, onCoverage]);

  if (error) return <ErrorState message={`Couldn't load history: ${error}`} onRetry={reload} />;
  if (!data) return loading ? <LoadingState /> : null;

  const elevUnit = unitLabel("elevation", system);
  const rows = shapeHistoryWeeks(data.weeks, system);
  const combinedSummary = [
    data.recent_4wk.sentence,
    data.ytd.sentence,
    data.intensity_12wk.sentence,
  ].join(" ");

  return (
    <div className="space-y-5">
      <div>
        <h3 className="text-lg font-semibold text-gray-100">How much have I been doing?</h3>
        <p className="text-xs text-gray-400 mt-0.5">
          Weekly training volume by intensity zone, against last year and your 42-day rolling
          average.
        </p>
      </div>

      {!data.has_data ? (
        <EmptyState>
          {data.coverage.covered_through == null
            ? "No activities synced yet."
            : "No activities recorded for this mode yet."}
        </EmptyState>
      ) : (
        <ChartCard
          title={metric === "hours" ? "Weekly hours" : "Weekly climbing"}
          subtitle={`Last ${weeks} Monday–Sunday weeks`}
          badge={
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto"
              onClick={() => draftToCoach("How much have I been doing?", combinedSummary)}
            >
              Ask coach about this
            </Button>
          }
        >
          <div className="space-y-1.5 text-sm text-gray-100 leading-relaxed mb-4">
            <p>{data.recent_4wk.sentence}</p>
            <p>{data.ytd.sentence}</p>
            <p>{data.intensity_12wk.sentence}</p>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="flex flex-wrap gap-3">
              <Toggle
                label="Metric"
                options={METRIC_OPTIONS}
                value={metric}
                onChange={setMetric}
              />
              <Toggle
                label="Time span"
                options={WEEK_OPTIONS}
                value={weeks}
                onChange={setWeeks}
              />
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
              {metric === "hours" ? (
                <>
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: EASY_COLOR }} />
                    Easy
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: MOD_COLOR }} />
                    Mod
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: HARD_COLOR }} />
                    Hard
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: NO_HR_COLOR }} />
                    No HR
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="h-0.5 w-3.5 inline-block" style={{ backgroundColor: CTL_COLOR }} />
                    42d avg
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span
                      className="h-0.5 w-3.5 inline-block border-t-2 border-dashed"
                      style={{ borderColor: LAST_YEAR_COLOR }}
                    />
                    Last year
                  </span>
                </>
              ) : (
                <>
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: CLIMB_COLOR }} />
                    Climbing ({elevUnit})
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span
                      className="h-0.5 w-3.5 inline-block border-t-2 border-dashed"
                      style={{ borderColor: LAST_YEAR_COLOR }}
                    />
                    Last year
                  </span>
                </>
              )}
            </div>
          </div>

          <ResponsiveContainer width="100%" height={260}>
            <ComposedChart data={rows} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={GRID_COLOR} vertical={false} />
              <XAxis
                dataKey="weekStart"
                tick={TICK_STYLE}
                axisLine={AXIS_LINE}
                tickLine={false}
                tickFormatter={fmtWeekDate}
                interval="preserveStartEnd"
                minTickGap={28}
              />
              <YAxis
                tick={TICK_STYLE}
                axisLine={AXIS_LINE}
                tickLine={false}
                width={metric === "hours" ? 44 : 60}
                tickFormatter={(v) =>
                  metric === "hours" ? `${v}h` : `${Number(v).toLocaleString()}`
                }
              />
              <Tooltip
                content={<HistoryTip metric={metric} elevUnit={elevUnit} />}
                cursor={{ fill: "#374151", opacity: 0.35 }}
              />

              {metric === "hours" ? (
                <>
                  <Bar dataKey="easy" stackId="intensity" fill={EASY_COLOR} maxBarSize={18}>
                    {rows.map((r) => (
                      <Cell key={r.weekStart} fill={EASY_COLOR} fillOpacity={r.status === "partial" ? 0.55 : 0.9} />
                    ))}
                  </Bar>
                  <Bar dataKey="moderate" stackId="intensity" fill={MOD_COLOR} maxBarSize={18}>
                    {rows.map((r) => (
                      <Cell key={r.weekStart} fill={MOD_COLOR} fillOpacity={r.status === "partial" ? 0.55 : 0.9} />
                    ))}
                  </Bar>
                  <Bar dataKey="hard" stackId="intensity" fill={HARD_COLOR} maxBarSize={18}>
                    {rows.map((r) => (
                      <Cell key={r.weekStart} fill={HARD_COLOR} fillOpacity={r.status === "partial" ? 0.55 : 0.9} />
                    ))}
                  </Bar>
                  <Bar
                    dataKey="noHr"
                    stackId="intensity"
                    fill={NO_HR_COLOR}
                    maxBarSize={18}
                    radius={[3, 3, 0, 0]}
                  >
                    {rows.map((r) => (
                      <Cell key={r.weekStart} fill={NO_HR_COLOR} fillOpacity={r.status === "partial" ? 0.55 : 0.9} />
                    ))}
                  </Bar>
                  <Line
                    type="monotone"
                    dataKey="lastYear"
                    stroke={LAST_YEAR_COLOR}
                    strokeWidth={1.75}
                    strokeDasharray="4 4"
                    dot={false}
                    connectNulls={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="ctl"
                    stroke={CTL_COLOR}
                    strokeWidth={2}
                    dot={false}
                    connectNulls={false}
                  />
                </>
              ) : (
                <>
                  <Bar dataKey="climb" maxBarSize={18} radius={[3, 3, 0, 0]}>
                    {rows.map((r) => (
                      <Cell
                        key={r.weekStart}
                        fill={CLIMB_COLOR}
                        fillOpacity={r.status === "partial" ? 0.55 : 0.85}
                      />
                    ))}
                  </Bar>
                  <Line
                    type="monotone"
                    dataKey="lastYearClimb"
                    stroke={LAST_YEAR_COLOR}
                    strokeWidth={1.75}
                    strokeDasharray="4 4"
                    dot={false}
                    connectNulls={false}
                  />
                </>
              )}
            </ComposedChart>
          </ResponsiveContainer>

          <details className="mt-3 text-xs text-gray-500">
            <summary className="cursor-pointer hover:text-gray-300 select-none">
              How this is calculated
            </summary>
            <p className="mt-1.5 leading-relaxed text-gray-400">{data.methodology}</p>
          </details>
        </ChartCard>
      )}
    </div>
  );
}
