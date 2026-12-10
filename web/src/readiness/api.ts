import { fetchJson, jsonBody } from "../ui/api";
import type {
  ReadinessDayResponse,
  ReadinessListResponse,
  ReadinessPayload,
} from "./types";

export function fetchReadinessDay(date: string): Promise<ReadinessDayResponse> {
  return fetchJson<ReadinessDayResponse>(`/api/readiness/${date}`);
}

export function fetchReadinessRange(
  startDate: string,
  endDate: string,
): Promise<ReadinessListResponse> {
  return fetchJson<ReadinessListResponse>(
    `/api/readiness?start_date=${encodeURIComponent(startDate)}&end_date=${encodeURIComponent(endDate)}`,
  );
}

export function saveReadinessDay(
  date: string,
  payload: ReadinessPayload,
): Promise<ReadinessDayResponse & { alerts: ReadinessListResponse["alerts"] }> {
  return fetchJson(`/api/readiness/${date}`, jsonBody("PUT", payload));
}

export async function deleteReadinessDay(date: string): Promise<void> {
  await fetchJson<void>(`/api/readiness/${date}`, { method: "DELETE" });
}

export async function saveActivityRpe(
  activityId: number,
  perceivedExertion: number | null,
): Promise<void> {
  await fetchJson<void>(
    `/api/activities/${activityId}/notes`,
    jsonBody("PATCH", { perceived_exertion: perceivedExertion }),
  );
}
