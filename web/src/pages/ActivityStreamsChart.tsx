import { useEffect, useMemo, useRef, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AXIS_LINE, GRID_COLOR, TICK_STYLE, TOOLTIP_STYLE, fmtPace } from "../charts/tokens";
import { useUnits } from "../UnitsContext";
import Button from "../ui/Button";
import {
  defaultActiveChannels,
  formatElapsed,
  shapeStreamPoints,
  type ActivityStreamsResponse,
  type ChartStreamRow,
  type StreamChannel,
} from "./activityStreams";

interface Props {
  activityId: number;
  analysisStatus: string | null;
}

const CHANNEL_META: Record<StreamChannel, { label: string; color: string }> = {
  pace: { label: "Pace", color: "#38bdf8" },
  speed: { label: "Speed", color: "#38bdf8" },
  hr: { label: "Heart Rate", color: "#fb7185" },
  watts: { label: "Power", color: "#facc15" },
  altitude: { label: "Elevation", color: "#6b7280" },
  cadence: { label: "Cadence", color: "#a78bfa" },
};

export default function ActivityStreamsChart({ activityId, analysisStatus }: Props) {
  const units = useUnits();
  const [data, setData] = useState<ActivityStreamsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<StreamChannel[]>([]);
  const fetchAbortRef = useRef<AbortController | null>(null);
  const currentIdRef = useRef(activityId);
  currentIdRef.current = activityId;

  useEffect(() => {
    const controller = new AbortController();
    fetchAbortRef.current?.abort();
    fetchAbortRef.current = null;
    setLoading(true);
    setFetching(false);
    setError(null);
    setData(null);

    fetch(`/api/activities/${activityId}/streams`, { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((resp: ActivityStreamsResponse) => {
        if (controller.signal.aborted || currentIdRef.current !== activityId) return;
        setData(resp);
        setActive(defaultActiveChannels(resp.channels));
      })
      .catch((err) => {
        if (controller.signal.aborted || currentIdRef.current !== activityId) return;
        setError(err instanceof Error ? err.message : "Failed to load streams");
      })
      .finally(() => {
        if (!controller.signal.aborted && currentIdRef.current === activityId) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
      fetchAbortRef.current?.abort();
      fetchAbortRef.current = null;
    };
  }, [activityId]);

  async function handleFetchFromStrava() {
    const requestedId = activityId;
    fetchAbortRef.current?.abort();
    const controller = new AbortController();
    fetchAbortRef.current = controller;
    setFetching(true);
    setError(null);
    try {
      const res = await fetch(`/api/activities/${requestedId}/streams?fetch=true`, {
        signal: controller.signal,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      const resp: ActivityStreamsResponse = await res.json();
      if (controller.signal.aborted || currentIdRef.current !== requestedId) return;
      setData(resp);
      setActive(defaultActiveChannels(resp.channels));
    } catch (err) {
      if (controller.signal.aborted || currentIdRef.current !== requestedId) return;
      setError(err instanceof Error ? err.message : "Failed to fetch streams from Strava");
    } finally {
      if (!controller.signal.aborted && currentIdRef.current === requestedId) {
        setFetching(false);
      }
    }
  }

  function toggleChannel(ch: StreamChannel) {
    setActive((prev) => {
      if (prev.includes(ch)) {
        return prev.length > 1 ? prev.filter((c) => c !== ch) : prev;
      }
      return [...prev, ch];
    });
  }

  const rows: ChartStreamRow[] = useMemo(
    () => (data?.available ? shapeStreamPoints(data.points, (v, q) => units.convert(v, q)) : []),
    [data, units]
  );

  if (loading) {
    return (
      <section className="rounded-lg border border-gray-800 bg-gray-900/50 px-4 py-6 text-center text-xs text-gray-500">
        Loading stream chart…
      </section>
    );
  }

  if (analysisStatus === "skipped") {
    return null;
  }

  if (data?.no_streams) {
    return (
      <section className="rounded-lg border border-gray-800 bg-gray-900/50 px-4 py-3">
        <p className="text-xs text-gray-500">
          No GPS or sensor stream data is available on Strava for this activity.
        </p>
      </section>
    );
  }

  if (!data?.available || data.points.length === 0 || data.channels.length === 0) {
    return (
      <section className="rounded-lg border border-gray-800 bg-gray-900/50 px-4 py-3 flex items-center justify-between gap-3 flex-wrap">
        <div>
          <p className="text-xs font-medium text-gray-300">Activity Streams</p>
          <p className="text-xs text-gray-500">
            {error ?? "Not cached locally yet. Fetch once from Strava to view charts and enable offline reanalysis."}
          </p>
        </div>
        <Button size="sm" variant="secondary" onClick={handleFetchFromStrava} loading={fetching}>
          {fetching ? "Loading…" : "Load streams"}
        </Button>
      </section>
    );
  }

  const isRun = data.is_run;
  const activeSet = new Set(active);
  const lineChannels = active.filter((c) => c !== "altitude");
  const leftChannel = lineChannels[0] ?? null;
  const rightChannel = lineChannels[1] ?? null;

  function formatChannelValue(ch: StreamChannel, val: number): string {
    if (ch === "pace") return `${fmtPace(val)} ${units.label("pace")}`;
    if (ch === "speed") return `${val.toFixed(1)} ${units.label("speed")}`;
    if (ch === "hr") return `${Math.round(val)} bpm`;
    if (ch === "watts") return `${Math.round(val)} W`;
    if (ch === "altitude") return `${Math.round(val)} ${units.label("elevation")}`;
    return `${Math.round(val)} ${isRun ? "spm" : "rpm"}`;
  }

  function axisFormatter(ch: StreamChannel): (v: number) => string {
    if (ch === "pace") return (v) => fmtPace(v);
    if (ch === "speed") return (v) => `${v.toFixed(0)}`;
    return (v) => `${Math.round(v)}`;
  }

  function yAxisIdFor(ch: StreamChannel): string {
    if (ch === "altitude") return "alt";
    if (ch === leftChannel) return "left";
    if (ch === rightChannel) return "right";
    return ch;
  }

  const extraAxes = lineChannels.slice(2);

  return (
    <section className="space-y-2.5">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wide">
          Activity Streams
        </h4>
        <div className="flex items-center gap-1.5 flex-wrap">
          {data.channels.map((ch) => {
            const on = activeSet.has(ch);
            const meta = CHANNEL_META[ch];
            return (
              <button
                key={ch}
                type="button"
                onClick={() => toggleChannel(ch)}
                aria-pressed={on}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] transition-colors ${
                  on
                    ? "border-gray-600 bg-gray-800 text-gray-100"
                    : "border-gray-800 bg-gray-900/50 text-gray-500 hover:text-gray-300"
                }`}
              >
                <span
                  className="inline-block h-2 w-2 rounded-full"
                  style={{ backgroundColor: meta.color, opacity: on ? 1 : 0.35 }}
                />
                {meta.label}
              </button>
            );
          })}
        </div>
      </div>

      <div className="rounded-lg border border-gray-800 bg-gray-900/60 p-3">
        <ResponsiveContainer width="100%" height={210}>
          <ComposedChart data={rows} margin={{ top: 6, right: 6, left: 0, bottom: 2 }}>
            <CartesianGrid strokeDasharray="3 3" stroke={GRID_COLOR} vertical={false} />
            <XAxis
              dataKey="time_s"
              tickFormatter={formatElapsed}
              tick={TICK_STYLE}
              axisLine={AXIS_LINE}
              tickLine={false}
              minTickGap={36}
            />
            {leftChannel && (
              <YAxis
                yAxisId="left"
                orientation="left"
                reversed={leftChannel === "pace"}
                domain={["auto", "auto"]}
                tick={TICK_STYLE}
                axisLine={AXIS_LINE}
                tickLine={false}
                width={42}
                tickFormatter={axisFormatter(leftChannel)}
              />
            )}
            {rightChannel && (
              <YAxis
                yAxisId="right"
                orientation="right"
                reversed={rightChannel === "pace"}
                domain={["auto", "auto"]}
                tick={TICK_STYLE}
                axisLine={AXIS_LINE}
                tickLine={false}
                width={38}
                tickFormatter={axisFormatter(rightChannel)}
              />
            )}
            {extraAxes.map((ch) => (
              <YAxis
                key={ch}
                yAxisId={ch}
                hide
                reversed={ch === "pace"}
                domain={["auto", "auto"]}
              />
            ))}
            {activeSet.has("altitude") && (
              <YAxis yAxisId="alt" hide domain={["dataMin", "dataMax"]} />
            )}
            <Tooltip
              content={({ active: tipActive, payload }) => {
                if (!tipActive || !payload || payload.length === 0) return null;
                const pt = payload[0].payload as ChartStreamRow;
                return (
                  <div style={TOOLTIP_STYLE} className="px-2.5 py-2 space-y-1 shadow-lg">
                    <div className="text-[11px] font-medium text-gray-300 flex items-center gap-2">
                      <span>{formatElapsed(pt.time_s)}</span>
                      {pt.distance != null && (
                        <span className="text-gray-500">
                          {pt.distance.toFixed(2)} {units.label("distance")}
                        </span>
                      )}
                    </div>
                    {active.map((ch) => {
                      const v = pt[ch];
                      if (v == null) return null;
                      const meta = CHANNEL_META[ch];
                      return (
                        <div key={ch} className="flex items-center justify-between gap-4 text-xs">
                          <span className="flex items-center gap-1.5 text-gray-400">
                            <span
                              className="inline-block h-2 w-2 rounded-full"
                              style={{ backgroundColor: meta.color }}
                            />
                            {meta.label}
                          </span>
                          <span className="font-medium text-gray-100 tabular-nums">
                            {formatChannelValue(ch, v)}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                );
              }}
            />
            {activeSet.has("altitude") && (
              <Area
                yAxisId="alt"
                type="monotone"
                dataKey="altitude"
                stroke="#6b7280"
                strokeWidth={1}
                fill="#4b5563"
                fillOpacity={0.22}
                dot={false}
                isAnimationActive={false}
                connectNulls
              />
            )}
            {lineChannels.map((ch) => (
              <Line
                key={ch}
                yAxisId={yAxisIdFor(ch)}
                type="monotone"
                dataKey={ch}
                stroke={CHANNEL_META[ch].color}
                strokeWidth={1.75}
                dot={false}
                isAnimationActive={false}
                connectNulls
              />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
