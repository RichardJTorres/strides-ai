import { useState } from "react";
import { hrefFor } from "../../nav";
import { fetchJson } from "../../ui/api";
import Button from "../../ui/Button";
import { formatDate } from "../../ui/format";
import type { CoveragePayload } from "./analyticsData";

interface Props {
  coverage: CoveragePayload | null;
  onSynced: () => void;
}

/**
 * Header bar shown at the top of Analytics: data freshness ("Data through Sat Dec 12"),
 * a Sync button whenever data is behind today, and a collapsed list of recordings left out
 * of time totals with direct links to each activity.
 */
export default function CoverageBar({ coverage, onSynced }: Props) {
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);

  if (!coverage) return null;

  async function handleSync() {
    setSyncing(true);
    setSyncError(null);
    try {
      await fetchJson("/api/sync", { method: "POST" });
      onSynced();
    } catch (e: unknown) {
      setSyncError(e instanceof Error ? e.message : "Sync failed");
    } finally {
      setSyncing(false);
    }
  }

  const excluded = coverage.excluded_recordings;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-gray-400">
        <span className="inline-flex items-center gap-1.5">
          <span
            className={`h-2 w-2 rounded-full ${
              coverage.covered_through == null
                ? "bg-gray-600"
                : coverage.is_stale
                  ? "bg-amber-400"
                  : "bg-green-400"
            }`}
            aria-hidden="true"
          />
          {coverage.covered_through_label ? (
            <span>
              Data through <strong className="text-gray-200 font-medium">{coverage.covered_through_label}</strong>
            </span>
          ) : (
            <span>No synced data yet</span>
          )}
        </span>

        {coverage.is_stale && (
          <Button variant="secondary" size="sm" onClick={handleSync} disabled={syncing}>
            {syncing ? "Syncing…" : "Sync"}
          </Button>
        )}

        {syncError && (
          <span role="alert" className="text-red-400">
            {syncError}
          </span>
        )}
      </div>

      {excluded.length > 0 && (
        <details className="text-xs text-gray-400 bg-gray-900/60 border border-gray-800 rounded-md px-3 py-2">
          <summary className="cursor-pointer select-none hover:text-gray-200">
            {excluded.length} recording{excluded.length === 1 ? "" : "s"} left out of time totals
            {coverage.excluded_hours > 0 && ` (${coverage.excluded_hours.toFixed(1)} h)`}
          </summary>
          <p className="mt-1.5 text-gray-500">
            Distance and climbing still count; moving time, pace, and HR zones are excluded so
            unpaused recordings do not distort hours or load.
          </p>
          <ul className="mt-2 space-y-1">
            {excluded.map((r) => (
              <li key={r.activity_id} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                <span className="text-gray-500 tabular-nums">{formatDate(r.date, "short")}</span>
                <a
                  href={hrefFor("activities", r.activity_id)}
                  className="text-gray-200 underline hover:text-white"
                >
                  {r.name}
                </a>
                <span className="text-gray-500 tabular-nums">
                  {r.distance_formatted} in {r.duration_formatted}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
