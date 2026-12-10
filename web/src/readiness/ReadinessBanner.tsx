import { useCallback, useEffect, useState } from "react";
import { fetchReadinessDay } from "./api";
import ReadinessCheckIn from "./ReadinessCheckIn";
import {
  localDateIso,
  readinessSummaryChips,
  type ChipTone,
  type DailyReadiness,
  type ReadinessBaselines,
} from "./types";

const CHIP_STYLES: Record<ChipTone, string> = {
  green: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  yellow: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  red: "bg-red-500/15 text-red-300 border-red-500/30",
  default: "bg-gray-800 text-gray-300 border-gray-700",
};

/** Compact collapsible "Today's check-in" strip pinned above Coach chat. */
export default function ReadinessBanner() {
  const today = localDateIso();
  const [entry, setEntry] = useState<DailyReadiness | null>(null);
  const [baselines, setBaselines] = useState<ReadinessBaselines | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [open, setOpen] = useState(false);

  const load = useCallback(() => {
    setLoadError(false);
    return fetchReadinessDay(today)
      .then((res) => {
        setEntry(res.entry);
        setBaselines(res.baselines);
      })
      .catch(() => {
        setLoadError(true);
      })
      .finally(() => {
        setLoaded(true);
      });
  }, [today]);

  useEffect(() => {
    let live = true;
    setLoadError(false);
    fetchReadinessDay(today)
      .then((res) => {
        if (!live) return;
        setEntry(res.entry);
        setBaselines(res.baselines);
      })
      .catch(() => {
        if (live) setLoadError(true);
      })
      .finally(() => {
        if (live) setLoaded(true);
      });
    return () => {
      live = false;
    };
  }, [today]);

  if (!loaded) return null;

  const chips = readinessSummaryChips(entry, baselines);
  const hasLogged = chips.length > 0 || Boolean(entry?.notes);

  return (
    <div className="border-b border-gray-800/80 bg-gray-900/60">
      <div className="max-w-3xl mx-auto px-3 sm:px-4 py-2.5 pr-14 min-h-[48px] flex flex-col justify-center">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-gray-500 font-medium">Today</span>
          {loadError ? (
            <>
              <span className="text-amber-300/80">Couldn&apos;t load readiness check-in.</span>
              <button
                type="button"
                onClick={load}
                className="ml-auto text-xs text-gray-400 hover:text-gray-200 underline underline-offset-2 transition-colors"
              >
                Retry
              </button>
            </>
          ) : (
            <>
              {hasLogged ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  {chips.map((c) => (
                    <span
                      key={c.key}
                      className={`px-1.5 py-0.5 rounded border text-[11px] leading-tight ${CHIP_STYLES[c.tone]}`}
                    >
                      {c.text}
                    </span>
                  ))}
                  {entry?.notes && (
                    <span
                      className="text-gray-400 truncate max-w-[240px]"
                      title={entry.notes}
                    >
                      “{entry.notes}”
                    </span>
                  )}
                </div>
              ) : (
                <span className="text-gray-500">
                  No readiness check-in yet — log sleep, legs &amp; flags for your coach
                </span>
              )}
              <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                aria-expanded={open}
                className="ml-auto text-xs text-gray-400 hover:text-gray-200 underline underline-offset-2 transition-colors"
              >
                {open ? "Close" : hasLogged ? "Edit" : "10s check-in"}
              </button>
            </>
          )}
        </div>

        {open && !loadError && (
          <div className="mt-3 pt-3 border-t border-gray-800 max-w-md">
            <ReadinessCheckIn
              date={today}
              initial={entry}
              baselines={baselines}
              compact
              onSaved={(saved, nextBaselines) => {
                setEntry(saved);
                setBaselines(nextBaselines);
                setOpen(false);
              }}
              onDeleted={() => {
                setEntry(null);
                setOpen(false);
                // Refresh 28-day baselines after removing today's reading.
                fetchReadinessDay(today)
                  .then((res) => setBaselines(res.baselines))
                  .catch(() => {});
              }}
              onCancel={() => setOpen(false)}
            />
          </div>
        )}
      </div>
    </div>
  );
}
