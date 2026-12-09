import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { filterWeeks } from "./dateFilter";
import type { IntensityData } from "./api";

const names: Record<string, string> = { tss: "TSS", hrtss: "hrTSS", trimp: "TRIMP", zone_trimp: "Zone TRIMP estimate", srpe: "sRPE" };
const pct = (n: number | null) => n === null ? "—" : `${n.toFixed(0)}%`;
export default function IntensityCard({ data, since, until }: { data: IntensityData; since: string | null; until: string | null }) {
  const weeks = filterWeeks(data.weeks.map(w => ({ ...w, week: w.week_start })), since, until);
  return <section className="rounded-xl border border-gray-800 bg-gray-900 p-5 space-y-4">
    <h3 className="font-semibold text-gray-100">Weekly intensity & stress</h3>
    <p className="text-sm text-gray-400">{data.note}</p>
    {!weeks.length ? <p className="text-gray-400">No recorded sessions in this range.</p> : <>
      <div className="h-64" role="img" aria-label="Weekly estimated minutes in low, moderate, high, and unknown intensity; details in table below">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={weeks}>
            <CartesianGrid stroke="#374151" vertical={false} />
            <XAxis dataKey="week_start" tick={{ fill: "#9ca3af", fontSize: 11 }} />
            <YAxis unit=" min" tick={{ fill: "#9ca3af", fontSize: 11 }} />
            <Tooltip formatter={(value) => `${Number(value).toFixed(1)} min`} />
            <Legend />
            <Bar dataKey="low_minutes" name="Z1–Z2" stackId="zones" fill="#34d399" />
            <Bar dataKey="moderate_minutes" name="Z3" stackId="zones" fill="#fbbf24" />
            <Bar dataKey="high_minutes" name="Z4–Z5" stackId="zones" fill="#f87171" />
            <Bar dataKey="unknown_minutes" name="Unknown" stackId="zones" fill="#6b7280" />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="overflow-x-auto"><table className="w-full text-sm text-left text-gray-300">
        <caption className="text-left text-gray-400 pb-2">Split is % of zone-covered time. Whole-week totals; current week is incomplete. Stress totals cover scored sessions only.</caption>
        <thead><tr>{["Week", "Minutes", "Low / moderate / high", "Zone coverage", "Stress (separate scales)", "Stress coverage"].map(h => <th className="p-2" key={h}>{h}</th>)}</tr></thead>
        <tbody>{weeks.map(w => <tr key={w.week_start} className="border-t border-gray-800">
          <td className="p-2 whitespace-nowrap">{w.week_start}{w.is_current ? " (partial)" : ""}</td>
          <td className="p-2">{w.minutes.toFixed(0)}</td>
          <td className="p-2">{pct(w.low_pct)} / {pct(w.moderate_pct)} / {pct(w.high_pct)}</td>
          <td className="p-2">{pct(w.zone_coverage_pct)}</td>
          <td className="p-2">{Object.entries(w.stress).filter(([, v]) => v !== null).map(([k, v]) => `${names[k]}: ${v!.toFixed(1)}`).join("; ") || "Unscored"}</td>
          <td className="p-2">{pct(w.stress_coverage_pct)}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
  </section>;
}
