import { useState } from "react";
import { useApi } from "../ui/api";
import { Notice } from "../ui/states";

type StravaStatus = {
  configured: boolean;
  connected: boolean;
  athlete: string | null;
  redirect_uri: string;
};

// Set by the server's OAuth callback when it sends the browser back here.
const RESULT_TEXT: Record<string, { tone: "success" | "error"; text: string }> = {
  connected: { tone: "success", text: "Strava connected." },
  denied: { tone: "error", text: "Strava authorization was cancelled." },
  expired: { tone: "error", text: "That Strava sign-in expired or came from another tab. Try again." },
  failed: { tone: "error", text: "Strava accepted, but exchanging the code failed. Check the server log and try again." },
};

function takeCallbackResult(): string | null {
  const params = new URLSearchParams(location.search);
  const result = params.get("strava");
  if (result) {
    params.delete("strava");
    const query = params.toString();
    history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  }
  return result;
}

/** Strava connection state, with the link that starts the OAuth flow in this browser. */
export default function StravaConnection() {
  const { data, error } = useApi<StravaStatus>("/api/strava/status");
  // An initializer, not an effect: StrictMode runs effects twice and the second read finds the
  // parameter already stripped.
  const [result] = useState<string | null>(takeCallbackResult);

  const notice = result ? RESULT_TEXT[result] : undefined;

  return (
    <div className="mb-5 space-y-3">
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
      {error && <Notice tone="error">Could not load the Strava connection: {error}</Notice>}
      {data && !data.configured && (
        <Notice tone="warning">
          Set STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET on the server to connect Strava.
        </Notice>
      )}
      {data && data.configured && (
        <div className="flex flex-wrap items-center gap-4">
          <a
            href="/api/strava/connect"
            className="px-4 py-2 text-sm rounded-lg bg-[#fc4c02] hover:bg-[#e34402] text-white font-medium"
          >
            {data.connected ? "Reconnect Strava" : "Connect Strava"}
          </a>
          <span className="text-xs text-gray-400">
            {data.connected
              ? `Connected${data.athlete ? ` as ${data.athlete}` : ""}.`
              : "Not connected yet."}
          </span>
        </div>
      )}
      {data && data.configured && !data.connected && (
        <p className="text-xs text-gray-600">
          Your Strava API application's Authorization Callback Domain must be the host of{" "}
          <code className="text-gray-400">{data.redirect_uri}</code>.
        </p>
      )}
    </div>
  );
}
