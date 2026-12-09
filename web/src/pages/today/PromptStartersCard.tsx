import { hrefFor, navigate } from "../../nav";
import { useTheme } from "../../ui/theme";
import { handOffActivity, PENDING_CHAT_DRAFT_KEY } from "../chatActivityHandoff";
import type { PromptStarter } from "./prompts";

interface Props {
  starters: PromptStarter[];
}

export default function PromptStartersCard({ starters }: Props) {
  const theme = useTheme();

  function launchStarter(starter: PromptStarter) {
    try {
      sessionStorage.setItem(PENDING_CHAT_DRAFT_KEY, starter.draft);
    } catch { /* best-effort handoff */ }
    if (starter.attachActivity) {
      handOffActivity(starter.attachActivity);
    }
    navigate("chat");
  }

  if (starters.length === 0) return null;

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900 p-4 sm:p-5 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-gray-100">Ask Your Coach</h3>
          <p className="text-xs text-gray-500">Pre-fills a draft in Coach chat — edit before sending.</p>
        </div>
        <a href={hrefFor("chat")} className={`text-xs ${theme.accentClass} hover:underline`}>
          Open Coach →
        </a>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        {starters.map((starter) => (
          <button
            key={starter.id}
            type="button"
            onClick={() => launchStarter(starter)}
            className="group text-left rounded-lg border border-gray-800 bg-gray-950/60 px-3.5 py-2.5 hover:border-gray-700 hover:bg-gray-800/60 transition-colors flex items-center justify-between gap-3"
          >
            <div className="min-w-0">
              <div className="text-sm font-medium text-gray-200 group-hover:text-white truncate">
                {starter.label}
              </div>
              <div className="text-xs text-gray-500 truncate mt-0.5">{starter.subtitle}</div>
            </div>
            <span className={`shrink-0 text-sm ${theme.accentClass} opacity-70 group-hover:opacity-100 transition-opacity`}>
              →
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}
