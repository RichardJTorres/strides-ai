import { useCallback, useRef } from "react";
import { fetchJson, jsonBody } from "../../ui/api";
import { newRequestId, opsKey } from "./entryOps";
import type { CalendarOp } from "./types";

/** One atomic bulk write; throws with the server's reason. A retry of the same operations reuses
 *  its request id, so a change whose response was lost is not applied twice. */
export function useBulkWrite() {
  const attempt = useRef<{ key: string; id: string } | null>(null);
  return useCallback(async (ops: CalendarOp[]) => {
    const key = opsKey(ops);
    if (attempt.current?.key !== key) attempt.current = { key, id: newRequestId() };
    const result = await fetchJson<{ created: number[] }>(
      "/api/calendar/entries/bulk",
      jsonBody("POST", { ops, request_id: attempt.current.id }),
    );
    // Done: the same operations asked for again later are a new change.
    attempt.current = null;
    return result;
  }, []);
}
