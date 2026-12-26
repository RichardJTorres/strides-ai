import { useCallback, useEffect, useState } from "react";
import type { Mode } from "../../App";
import { navigate } from "../../nav";
import ProgressCard from "../../progress/ProgressCard";
import type { CoveragePayload } from "./analyticsData";
import CoverageBar from "./CoverageBar";
import HistoryTab from "./HistoryTab";
import RaceTab from "./RaceTab";

interface Props {
  mode: Mode;
  routeParam?: string | null;
  onSynced?: () => void;
}

export default function AnalyticsPage({ mode, routeParam, onSynced }: Props) {
  const [coverage, setCoverage] = useState<CoveragePayload | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  // Canonicalize any legacy #analytics/<section> hashes (e.g. #analytics/history, #analytics/insights).
  useEffect(() => {
    if (routeParam) {
      navigate("analytics", null, { replace: true });
    }
  }, [routeParam]);

  const handleCoverage = useCallback((c: CoveragePayload) => {
    setCoverage(c);
  }, []);

  const handleSynced = useCallback(() => {
    setReloadNonce((n) => n + 1);
    onSynced?.();
  }, [onSynced]);

  return (
    <div className="h-full overflow-y-auto">
      <div className="p-4 sm:p-6 space-y-6 max-w-5xl mx-auto">
        <div className="space-y-2">
          <h2 className="text-xl font-bold text-gray-100">Analytics</h2>
          <CoverageBar coverage={coverage} onSynced={handleSynced} />
        </div>

        <HistoryTab mode={mode} reloadNonce={reloadNonce} onCoverage={handleCoverage} />

        {/* Only renders when an upcoming race/event exists on the calendar. */}
        <RaceTab mode={mode} reloadNonce={reloadNonce} />

        {/* Existing Plan streak, Personal records, and Long-term progression. */}
        <ProgressCard mode={mode} refreshKey={reloadNonce} />
      </div>
    </div>
  );
}
