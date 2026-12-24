import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Mode, ThemeConfig } from "../App";
import { handleChatAdmission } from "./chatAdmission";
import { formatSyncFreshness } from "./syncFreshness";
import { hrefFor } from "../nav";
import NewRecordBanner from "../progress/NewRecordBanner";
import Spinner from "../ui/Spinner";
import ProposalCards, { type ProfileProposal } from "./profile/ProposalCards";
import { PENDING_CHAT_DRAFT_KEY, takeActivityHandoff } from "./chatActivityHandoff";

interface Message {
  id?: number;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  model?: string;
  // How the turn ended and what it saved, written by the app and kept apart from the reply.
  notice_text?: string | null;
  receipt_text?: string | null;
}

function TurnNotice({ message }: { message: Message }) {
  if (!message.notice_text) return null;
  return (
    <div className="mt-2 text-xs text-gray-500 italic whitespace-pre-line">
      {message.notice_text}
      {message.receipt_text ? `\n${message.receipt_text}` : ""}
    </div>
  );
}

interface Memory {
  category: string;
  content: string;
}

interface PlanChange {
  action: "set" | "delete";
  date: string;
  workout_type?: string;
}

interface PickerActivity {
  id: number;
  name: string | null;
  date: string | null;
  sport_type: string | null;
  deep_dive_report: string | null;
}

interface AttachedActivity {
  id: number;
  name: string;
  date: string;
  hasDeepDive: boolean;
}

interface Props {
  mode: Mode;
  theme: ThemeConfig;
  supportsAttachments: boolean;
  lastSyncAt: string | null;
  onSynced: () => void;
}

const SCROLL_KEY = "chat_scroll";
const PAGE_SIZE = 40;
const MIN_INPUT_HEIGHT = 52;
const MAX_INPUT_HEIGHT = 200; // about 7 lines, then the box scrolls

function TypingIndicator() {
  return (
    <div className="flex items-center gap-1.5 py-1">
      {[0, 1, 2].map((i) => (
        <span
          key={i}
          className="w-2 h-2 rounded-full bg-gray-500 animate-bounce"
          style={{ animationDelay: `${i * 160}ms`, animationDuration: "1s" }}
        />
      ))}
    </div>
  );
}

// Memoized so it doesn't re-render on every input keystroke
const MessageList = memo(function MessageList({
  messages,
  savedMemories,
  planChanges,
  profileProposals,
  streamingIndex,
  stopping,
  highlightedId,
  hasOlderMessages,
  loadingOlder,
  onLoadOlder,
  scrollContainerRef,
  bottomRef,
  mode,
  theme,
}: {
  messages: Message[];
  savedMemories: Memory[];
  planChanges: PlanChange[];
  profileProposals: ProfileProposal[];
  streamingIndex: number | null;
  stopping: boolean;
  highlightedId: number | null;
  hasOlderMessages: boolean;
  loadingOlder: boolean;
  onLoadOlder: () => void;
  scrollContainerRef: React.RefObject<HTMLDivElement>;
  bottomRef: React.RefObject<HTMLDivElement>;
  mode: Mode;
  theme: ThemeConfig;
}) {
  const emptyStateText = {
    running: {
      heading: "How can I help with your running?",
      sub: "Ask about your recent runs, training load, race prep, or anything else.",
    },
    cycling: {
      heading: "How can I help with your cycling?",
      sub: "Ask about your recent rides, training load, race prep, or anything else.",
    },
    hybrid: {
      heading: "How can I help with your training?",
      sub: "Ask about your running and cycling, cross-training load, or anything else.",
    },
    lifting: {
      heading: "How can I help with your lifting?",
      sub: "Ask about your recent sessions, volume, strength progress, or programming.",
    },
  }[mode];

  return (
    <div ref={scrollContainerRef} className="flex-1 overflow-y-auto">
      <div className="max-w-3xl mx-auto px-3 sm:px-4 py-6 sm:py-8">
        {hasOlderMessages && (
          <div className="flex justify-center mb-6">
            <button
              onClick={onLoadOlder}
              disabled={loadingOlder}
              className="text-sm text-gray-400 hover:text-gray-200 border border-gray-700 hover:border-gray-500 rounded-full px-4 py-1.5 transition-colors disabled:opacity-40"
            >
              {loadingOlder ? "Loading…" : "Load older messages"}
            </button>
          </div>
        )}

        {messages.length === 0 && !hasOlderMessages && (
          <div className="text-center mt-16 sm:mt-24 px-4">
            <h2 className="text-lg sm:text-xl font-semibold text-gray-200 mb-2">
              {emptyStateText.heading}
            </h2>
            <p className="text-gray-500 text-sm">
              {emptyStateText.sub}
            </p>
          </div>
        )}

        <div className="space-y-6">
          {messages.map((m, i) =>
            m.role === "user" ? (
              <div
                key={m.id ?? `session-${i}`}
                data-message-id={m.id}
                className={`flex justify-end transition-all duration-500 ${
                  highlightedId !== null && m.id === highlightedId
                    ? "opacity-100 scale-[1.01]"
                    : ""
                }`}
              >
                <div
                  className={`max-w-[88%] sm:max-w-[75%] rounded-2xl px-4 py-3 text-[15px] leading-relaxed border transition-colors duration-700 ${
                    highlightedId !== null && m.id === highlightedId
                      ? `bg-gray-700 ${theme.accentBorder}`
                      : "bg-gray-800 text-gray-100 border-gray-700/50"
                  }`}
                >
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {m.content}
                  </ReactMarkdown>
                </div>
              </div>
            ) : (
              <div
                key={m.id ?? `session-${i}`}
                data-message-id={m.id}
                className={`text-[15px] leading-relaxed text-gray-100 coach-message transition-colors duration-700 rounded-xl ${
                  highlightedId !== null && m.id === highlightedId
                    ? `${theme.accentBg} px-3 py-1 -mx-3`
                    : ""
                }`}
              >
                {i === streamingIndex && !m.content ? (
                  stopping ? (
                    <p className="text-xs text-gray-400 italic py-1">Stopping…</p>
                  ) : (
                    <TypingIndicator />
                  )
                ) : (
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {m.content || (m.notice_text ? "" : "…")}
                  </ReactMarkdown>
                )}
                {i === streamingIndex && stopping && m.content && (
                  <p className="mt-2 text-xs text-gray-400 italic">Stopping…</p>
                )}
                {i !== streamingIndex && <TurnNotice message={m} />}
                {m.model && i !== streamingIndex && (
                  <p className="text-[10px] text-gray-700 mt-1">{m.model}</p>
                )}
              </div>
            )
          )}
        </div>

        {savedMemories.length > 0 && (
          <div className="mt-4 text-xs text-gray-600 italic text-center">
            Remembered:{" "}
            {savedMemories.map((m) => `[${m.category}] ${m.content}`).join(" · ")}
            {" — "}
            <a href={hrefFor("memories")} className="underline hover:text-gray-400">View memories</a>
          </div>
        )}

        {planChanges.length > 0 && (
          <div className="mt-2 text-xs text-gray-600 italic text-center">
            Calendar updated:{" "}
            {planChanges.filter((c) => c.action === "set").length > 0 &&
              `scheduled ${planChanges.filter((c) => c.action === "set").length}`}
            {planChanges.filter((c) => c.action === "set").length > 0 &&
              planChanges.filter((c) => c.action === "delete").length > 0 &&
              ", "}
            {planChanges.filter((c) => c.action === "delete").length > 0 &&
              `removed ${planChanges.filter((c) => c.action === "delete").length}`}
            {" — "}
            {/* Opens on the first day the coach changed, so the edit is in view. */}
            <a
              href={hrefFor("calendar", planChanges.map((c) => c.date).filter(Boolean).sort()[0])}
              className="underline hover:text-gray-400"
            >
              View calendar
            </a>
          </div>
        )}

        {profileProposals.length > 0 && (
          <ProposalCards key={JSON.stringify(profileProposals)} proposals={profileProposals} theme={theme} />
        )}

        <div ref={bottomRef} />
      </div>
    </div>
  );
});


function escapeRegex(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlightMatch(text: string, query: string): string {
  if (!query) return text;
  const re = new RegExp(`(${escapeRegex(query)})`, "gi");
  return text.replace(re, "**$1**");
}

function formatDate(created_at: string): string {
  try {
    return new Date(created_at + "Z").toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return created_at.slice(0, 10);
  }
}

type TurnEvents = {
  memories?: Memory[];
  plan_changes?: PlanChange[];
  profile_proposals?: ProfileProposal[];
};
type ActiveTurn = { id: number; status: string; partial_text: string; events: TurnEvents };

// null = no turn; undefined = the request failed (callers retry rather than assume "finished").
async function fetchActiveTurn(mode: string): Promise<ActiveTurn | null | undefined> {
  try {
    const r = await fetch(`/api/chat/active?mode=${mode}`);
    if (!r.ok) return undefined;
    return (await r.json()).turn ?? null;
  } catch {
    return undefined;
  }
}

export default function Chat({ mode, theme, supportsAttachments, lastSyncAt, onSynced }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [oldestLoadedId, setOldestLoadedId] = useState<number | null>(null);
  const [hasOlderMessages, setHasOlderMessages] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [highlightedId, setHighlightedId] = useState<number | null>(null);
  const highlightTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const [input, setInput] = useState("");
  const [sendError, setSendError] = useState("");
  const [streamingIndex, setStreamingIndex] = useState<number | null>(null);
  const [stopping, setStopping] = useState(false);
  const [savedMemories, setSavedMemories] = useState<Memory[]>([]);
  const [planChanges, setPlanChanges] = useState<PlanChange[]>([]);
  const [profileProposals, setProfileProposals] = useState<ProfileProposal[]>([]);
  // True while we are following a turn that kept running after this page was left or reloaded.
  const [reattached, setReattached] = useState(false);

  const [attachedFiles, setAttachedFiles] = useState<File[]>([]);
  const [previewUrls, setPreviewUrls] = useState<string[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [attachedActivities, setAttachedActivities] = useState<AttachedActivity[]>([]);
  const [activityPickerOpen, setActivityPickerOpen] = useState(false);
  const [pickerActivities, setPickerActivities] = useState<PickerActivity[] | null>(null);
  const [pickerLoading, setPickerLoading] = useState(false);
  const [pickerSyncing, setPickerSyncing] = useState(false);
  const [pickerQuery, setPickerQuery] = useState("");


  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<Message[]>([]);
  const [searching, setSearching] = useState(false);
  const searchDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const bottomRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const stopRequestedRef = useRef(false);
  const pollNowRef = useRef<(() => void) | null>(null);
  const blobUrlsInMessagesRef = useRef<string[]>([]);

  // Closing the stream is safe: the server keeps generating and stores the reply, and the
  // remount below picks the turn back up (GET /api/chat/active).
  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
      blobUrlsInMessagesRef.current.forEach((u) => URL.revokeObjectURL(u));
    };
  }, []);

  // Pick up a "Discuss in chat" handoff from the Activities panel, if any.
  // Chat remounts on mode change (key={mode} in App.tsx), so this only needs
  // to run once per mount — consume and clear immediately so it never re-fires.
  useEffect(() => {
    const pending = takeActivityHandoff();
    if (pending) attachActivity(pending);
  }, []);

  // A drafted message from Analytics (e.g. "apply this recommendation to my plan"): prefill the
  // input so the athlete can review and send it; the coach then edits the calendar through
  // update_training_plan, which is validated against the same training state.
  useEffect(() => {
    const draft = sessionStorage.getItem(PENDING_CHAT_DRAFT_KEY);
    if (!draft) return;
    sessionStorage.removeItem(PENDING_CHAT_DRAFT_KEY);
    setInput(draft);
  }, []);

  // Reset and reload history whenever mode changes
  useEffect(() => {
    setMessages([]);
    setOldestLoadedId(null);
    setHasOlderMessages(false);
    setSavedMemories([]);
    setPlanChanges([]);
    setProfileProposals([]);
    setStopping(false);
    stopRequestedRef.current = false;
    setSearchOpen(false);
    sessionStorage.removeItem(SCROLL_KEY);

    // Read the turn before history: if it finishes in between, history already has the reply and
    // the first poll tick clears the placeholder.
    fetchActiveTurn(mode)
      .then(async (turn) => {
        const r = await fetch(`/api/history?limit=${PAGE_SIZE}&mode=${mode}`);
        return { turn, ...(await r.json()) };
      })
      .then(async ({ turn, messages: msgs, total }: { turn: ActiveTurn | null | undefined; messages: Message[]; total: number }) => {
        let shown = msgs;
        // A turn that kept running (or finished unseen) while this page was away.
        if (turn?.status === "running") {
          shown = [...msgs, { role: "assistant", content: turn.partial_text }];
          setStreamingIndex(shown.length - 1);
          setReattached(true);
        } else if (turn) {
          applyTurnEvents(turn.events);
        }
        setMessages(shown);
        if (msgs.length > 0) {
          setOldestLoadedId(msgs[0].id ?? null);
        }
        setHasOlderMessages(total > msgs.length);
        requestAnimationFrame(() => {
          const el = scrollContainerRef.current;
          if (el) el.scrollTop = el.scrollHeight;
        });
      })
      .catch(() => {/* leave messages empty on error */});
  }, [mode]);

  function applyTurnEvents(events: TurnEvents) {
    setSavedMemories(events.memories ?? []);
    setPlanChanges(events.plan_changes ?? []);
    setProfileProposals(events.profile_proposals ?? []);
  }

  // Follow a reattached turn until it finishes, then show the stored reply and its events.
  useEffect(() => {
    if (!reattached) return;
    let cancelled = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const schedule = () => {
      if (cancelled) return;
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(poll, stopRequestedRef.current ? 200 : 1500);
    };

    const poll = async () => {
      if (cancelled || inFlight) return;
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
      inFlight = true;
      let finished = false;
      try {
        const turn = await fetchActiveTurn(mode);
        if (cancelled) return;
        if (turn === undefined) return;
        if (turn?.status === "running") {
          setMessages((prev) =>
            prev.map((m, i) => (i === prev.length - 1 ? { ...m, content: turn.partial_text } : m))
          );
          if (isNearBottom()) scrollToBottom();
          return;
        }
        finished = true;
        try {
          const r = await fetch(`/api/history?limit=${PAGE_SIZE}&mode=${mode}`);
          const { messages: msgs } = await r.json();
          if (!cancelled) setMessages(msgs);
        } catch {
          // keep the partial text on screen
        }
        if (cancelled) return;
        if (turn) applyTurnEvents(turn.events);
        setStreamingIndex(null);
        setReattached(false);
        setStopping(false);
        stopRequestedRef.current = false;
      } finally {
        inFlight = false;
        if (!finished && !cancelled) schedule();
      }
    };

    pollNowRef.current = () => {
      if (inFlight) return;
      poll();
    };
    schedule();
    return () => {
      cancelled = true;
      pollNowRef.current = null;
      if (timer !== null) clearTimeout(timer);
    };
  }, [reattached, mode]);

  async function stop() {
    if (stopping) return;
    setStopping(true);
    stopRequestedRef.current = true;
    try {
      const res = await fetch(`/api/chat/cancel?mode=${mode}`, { method: "POST" });
      if (!res.ok && stopRequestedRef.current) {
        stopRequestedRef.current = false;
        setStopping(false);
        return;
      }
      pollNowRef.current?.();
    } catch {
      if (stopRequestedRef.current) {
        stopRequestedRef.current = false;
        setStopping(false);
      }
    }
  }

  // Persist scroll position on every scroll
  useEffect(() => {
    const el = scrollContainerRef.current;
    if (!el) return;
    const save = () => sessionStorage.setItem(SCROLL_KEY, String(el.scrollTop));
    el.addEventListener("scroll", save);
    return () => el.removeEventListener("scroll", save);
  }, []);


  // Ctrl+F / Cmd+F → open search
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key === "f") {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      }
      if (e.key === "Escape" && searchOpen) {
        setSearchOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [searchOpen]);

  // Focus search input when opened
  useEffect(() => {
    if (searchOpen) {
      requestAnimationFrame(() => searchInputRef.current?.focus());
    } else {
      setSearchQuery("");
      setSearchResults([]);
    }
  }, [searchOpen]);

  // Debounced search
  useEffect(() => {
    if (searchDebounceRef.current) clearTimeout(searchDebounceRef.current);
    if (!searchQuery.trim()) {
      setSearchResults([]);
      return;
    }
    searchDebounceRef.current = setTimeout(async () => {
      setSearching(true);
      try {
        const res = await fetch(
          `/api/history/search?q=${encodeURIComponent(searchQuery.trim())}&limit=20&mode=${mode}`
        );
        const { results } = await res.json();
        setSearchResults(res.ok && Array.isArray(results) ? results : []);
      } catch {
        setSearchResults([]); // a failed search shows no matches rather than throwing
      } finally {
        setSearching(false);
      }
    }, 300);
  }, [searchQuery, mode]);

  const loadOlderMessages = useCallback(async () => {
    if (!oldestLoadedId || loadingOlder) return;
    setLoadingOlder(true);
    const el = scrollContainerRef.current;
    const prevScrollHeight = el?.scrollHeight ?? 0;
    try {
      const res = await fetch(
        `/api/history/older?before_id=${oldestLoadedId}&limit=${PAGE_SIZE}&mode=${mode}`
      );
      const { messages: older }: { messages: Message[] } = await res.json();
      if (older.length === 0) {
        setHasOlderMessages(false);
        return;
      }
      setMessages((prev) => [...older, ...prev]);
      setOldestLoadedId(older[0].id ?? null);
      if (older.length < PAGE_SIZE) setHasOlderMessages(false);
      // Preserve scroll position: restore the delta from the new content above
      requestAnimationFrame(() => {
        if (el) {
          el.scrollTop = el.scrollHeight - prevScrollHeight;
        }
      });
    } finally {
      setLoadingOlder(false);
    }
  }, [oldestLoadedId, loadingOlder, mode]);

  function flashHighlight(id: number) {
    if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
    setHighlightedId(id);
    highlightTimerRef.current = setTimeout(() => setHighlightedId(null), 2000);
  }

  async function jumpToMessage(target: Message) {
    if (!target.id) return;
    setSearchOpen(false);

    // Check if already loaded
    const alreadyLoaded = messages.some((m) => m.id === target.id);

    if (!alreadyLoaded) {
      // Load older messages until the target id is present
      let currentOldest = oldestLoadedId;
      let keepLoading = currentOldest !== null && currentOldest > target.id;
      while (keepLoading) {
        setLoadingOlder(true);
        try {
          const res = await fetch(
            `/api/history/older?before_id=${currentOldest}&limit=${PAGE_SIZE}&mode=${mode}`
          );
          const { messages: older }: { messages: Message[] } = await res.json();
          if (older.length === 0) { keepLoading = false; break; }
          const el = scrollContainerRef.current;
          const prevScrollHeight = el?.scrollHeight ?? 0;
          setMessages((prev) => [...older, ...prev]);
          currentOldest = older[0].id ?? null;
          setOldestLoadedId(currentOldest);
          if (older.length < PAGE_SIZE) { setHasOlderMessages(false); keepLoading = false; }
          else keepLoading = currentOldest !== null && currentOldest > target.id;
          // Preserve scroll
          requestAnimationFrame(() => {
            if (el) el.scrollTop = el.scrollHeight - prevScrollHeight;
          });
        } finally {
          setLoadingOlder(false);
        }
      }
    }

    // Give React time to commit new messages to DOM before scrolling
    setTimeout(() => {
      const el = document.querySelector(`[data-message-id="${target.id}"]`);
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
      flashHighlight(target.id!);
    }, 50);
  }

  function pickerFiltered(rows: PickerActivity[], query: string): PickerActivity[] {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? rows.filter((a) => (a.name || "").toLowerCase().includes(q) || (a.date || "").includes(q))
      : rows;
    return filtered.slice(0, 20);
  }

  function attachActivity(a: PickerActivity) {
    setAttachedActivities((prev) =>
      prev.some((x) => x.id === a.id)
        ? prev
        : [...prev, { id: a.id, name: a.name || "Untitled", date: a.date || "?", hasDeepDive: !!a.deep_dive_report }]
    );
    setActivityPickerOpen(false);
  }

  function removeAttachedActivity(id: number) {
    setAttachedActivities((prev) => prev.filter((a) => a.id !== id));
  }

  function loadPickerActivities() {
    setPickerLoading(true);
    fetch(`/api/activities?mode=${mode}`)
      .then((r) => r.json())
      .then((rows: PickerActivity[]) => {
        setPickerActivities([...rows].sort((a, b) => (b.date || "").localeCompare(a.date || "")));
      })
      .catch(() => setPickerActivities([]))
      .finally(() => setPickerLoading(false));
  }

  function toggleActivityPicker() {
    setActivityPickerOpen((open) => {
      if (!open && !pickerActivities) loadPickerActivities();
      return !open;
    });
  }

  async function syncNowFromPicker() {
    setPickerSyncing(true);
    try {
      await fetch("/api/sync", { method: "POST" });
      onSynced();
      loadPickerActivities();
    } finally {
      setPickerSyncing(false);
    }
  }

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const newFiles = Array.from(e.target.files ?? []);
    if (newFiles.length === 0) return;
    setAttachedFiles((prev) => [...prev, ...newFiles]);
    setPreviewUrls((prev) => [
      ...prev,
      ...newFiles.map((f) => (f.type.startsWith("image/") ? URL.createObjectURL(f) : "")),
    ]);
    e.target.value = ""; // allow re-selecting the same file
  }

  function removeAttachment(index: number) {
    const url = previewUrls[index];
    if (url) URL.revokeObjectURL(url);
    setAttachedFiles((prev) => prev.filter((_, i) => i !== index));
    setPreviewUrls((prev) => prev.filter((_, i) => i !== index));
  }

  // Grow with the content up to MAX_INPUT_HEIGHT, then scroll. Runs on every value change, so
  // typing, a prefilled draft, a restored draft and clearing after send all resize the same way.
  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    // scrollHeight excludes the border; the box is border-box.
    const full = el.scrollHeight + (el.offsetHeight - el.clientHeight);
    el.style.height = Math.max(MIN_INPUT_HEIGHT, Math.min(full, MAX_INPUT_HEIGHT)) + "px";
    el.style.overflowY = full > MAX_INPUT_HEIGHT ? "auto" : "hidden";
  }, [input]);

  function isNearBottom() {
    const el = scrollContainerRef.current;
    if (!el) return true;
    return el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }

  function scrollToBottom() {
    const el = scrollContainerRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }

  async function send() {
    const text = input.trim();
    if ((!text && attachedFiles.length === 0 && attachedActivities.length === 0) || streamingIndex !== null) return;

    // Snapshot files and activities before clearing state
    const filesToSend = attachedFiles;
    const snapshotUrls = previewUrls;
    const activitiesToSend = attachedActivities;

    // Build the optimistic user message — use blob URLs for images so they
    // render immediately; text files and activities fall back to a note line
    const attachmentLines = [
      ...filesToSend.map((f, i) => (snapshotUrls[i] ? `![${f.name}](${snapshotUrls[i]})` : `📎 ${f.name}`)),
      ...activitiesToSend.map((a) => `📎 Activity: ${a.name} (${a.date})`),
    ];
    const attachmentNote = attachmentLines.length > 0 ? "\n\n" + attachmentLines.join("\n") : "";
    const optimisticContent = text + attachmentNote;

    // Track blob URLs embedded in the message; revoke on unmount
    snapshotUrls.forEach((u) => { if (u) blobUrlsInMessagesRef.current.push(u); });

    // The text leaves the box as soon as it is sent; it comes back if the server refuses it.
    setInput("");
    let admitted = false;
    let handedOff = false;
    stopRequestedRef.current = false;
    setStopping(false);

    setSendError("");
    setSavedMemories([]);
    setPlanChanges([]);
    setProfileProposals([]);

    const assistantIndex = messages.length + 1;

    setMessages((prev) => [
      ...prev,
      { role: "user", content: optimisticContent },
      { role: "assistant", content: "" },
    ]);
    setStreamingIndex(assistantIndex);

    requestAnimationFrame(() => scrollToBottom());

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const formData = new FormData();
      formData.append("message", text);
      formData.append("mode", mode);
      for (const file of filesToSend) {
        formData.append("files", file);
      }
      for (const activity of activitiesToSend) {
        formData.append("activity_ids", String(activity.id));
      }

      const res = await fetch("/api/chat", {
        method: "POST",
        body: formData,
        signal: controller.signal,
      });

      const rejection = res.status === 413
        ? await res.clone().json().then((body) => (typeof body?.detail === "string" ? body.detail : undefined), () => undefined)
        : undefined;
      if (!handleChatAdmission(res, () => {
        admitted = true;
        setAttachedFiles([]);
        setPreviewUrls([]);
        setAttachedActivities([]);
      }, (error) => {
        setMessages((prev) => prev.slice(0, assistantIndex - 1));
        setInput(text);
        setSendError(error);
      }, rejection)) return;
      if (stopRequestedRef.current) {
        // Stop was clicked before the server had registered the turn; cancel it now.
        fetch(`/api/chat/cancel?mode=${mode}`, { method: "POST" }).catch(() => {});
      }
      if (!res.body) throw new Error("Request failed");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const payload = line.slice(6).replace(/\\n/g, "\n");
          if (payload === "[DONE]") break;

          if (payload.startsWith("[MODEL]")) {
            const label = payload.slice(7);
            setMessages((prev) =>
              prev.map((m, i) => (i === assistantIndex ? { ...m, model: label } : m))
            );
            continue;
          }

          if (payload.startsWith("[MEMORIES]")) {
            try {
              const mems: Memory[] = JSON.parse(payload.slice(10));
              setSavedMemories(mems);
            } catch {
              // ignore
            }
            continue;
          }

          if (payload.startsWith("[PLAN_UPDATED]")) {
            try {
              const changes: PlanChange[] = JSON.parse(payload.slice(14));
              setPlanChanges(changes);
            } catch {
              // ignore
            }
            continue;
          }

          if (payload.startsWith("[PROFILE_PROPOSAL]")) {
            try {
              setProfileProposals(JSON.parse(payload.slice("[PROFILE_PROPOSAL]".length)));
            } catch {
              // ignore
            }
            continue;
          }

          if (payload.startsWith("[NOTICE]")) {
            try {
              // Parse the raw line: the newline unescaping above would break the JSON string.
              const notice = JSON.parse(line.slice(6 + "[NOTICE]".length));
              setMessages((prev) =>
                prev.map((m, i) =>
                  i === assistantIndex
                    ? {
                        ...m,
                        notice_text: [notice.text, notice.detail].filter(Boolean).join(" "),
                        receipt_text: notice.receipt_text,
                      }
                    : m
                )
              );
            } catch {
              // ignore
            }
            continue;
          }

          setMessages((prev) =>
            prev.map((m, i) => (i === assistantIndex ? { ...m, content: m.content + payload } : m))
          );
          if (isNearBottom()) scrollToBottom();
        }
      }
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") return;
      if (admitted) {
        // The connection dropped but the server is still generating: follow it by polling.
        handedOff = true;
        setReattached(true);
        return;
      }
      setInput((cur) => cur || text);
      setMessages((prev) =>
        prev.map((m, i) =>
          i === assistantIndex ? { ...m, content: "_Error: could not reach the server._" } : m
        )
      );
    } finally {
      if (!handedOff) {
        setStreamingIndex(null);
        setStopping(false);
        stopRequestedRef.current = false;
      }
      scrollToBottom();
    }
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  return (
    <div className="flex flex-col h-full bg-gray-950 relative">
      <NewRecordBanner mode={mode} />
      {/* Search toggle button */}
      <button
        onClick={() => setSearchOpen((o) => !o)}
        title="Search conversation (Ctrl+F)"
        className={`absolute top-3 right-3 z-10 w-9 h-9 rounded-lg flex items-center justify-center transition-colors ${
          searchOpen
            ? `${theme.accentButton} text-white`
            : "text-gray-500 hover:text-gray-300 hover:bg-gray-800"
        }`}
      >
        <svg width="15" height="15" viewBox="0 0 15 15" fill="none">
          <path
            d="M10 6.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Zm-.9 3.4 2.5 2.5"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
        </svg>
      </button>

      {/* Search panel */}
      {searchOpen && (
        <div className="border-b border-gray-800 bg-gray-950 z-10">
          <div className="max-w-3xl mx-auto px-3 sm:px-4 py-3">
            <div className="relative">
              <input
                ref={searchInputRef}
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search conversation…"
                className={`w-full bg-gray-800 border border-gray-700/60 rounded-xl px-4 py-2.5 pr-10 text-[14px] text-gray-100 placeholder-gray-500 focus:outline-none ${theme.accentFocus}`}
              />
              {searchQuery && (
                <button
                  onClick={() => { setSearchQuery(""); setSearchResults([]); }}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300"
                >
                  <svg width="12" height="12" viewBox="0 0 12 12" fill="none">
                    <path d="M1 1l10 10M11 1L1 11" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                  </svg>
                </button>
              )}
            </div>

            {searching && (
              <p className="text-xs text-gray-500 mt-2 pl-1">Searching…</p>
            )}

            {!searching && searchResults.length > 0 && (
              <ul className="mt-2 space-y-1 max-h-64 overflow-y-auto">
                {searchResults.map((r) => (
                  <li key={r.id}>
                    <button
                      onClick={() => jumpToMessage(r)}
                      className="w-full text-left rounded-lg px-3 py-2 hover:bg-gray-800 transition-colors group"
                    >
                      <div className="flex items-center gap-2 mb-0.5">
                        <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${
                          r.role === "user" ? "bg-gray-700 text-gray-300" : `${theme.accentBg} ${theme.accentClass}`
                        }`}>
                          {r.role === "user" ? "You" : "Coach"}
                        </span>
                        {r.created_at && (
                          <span className="text-[11px] text-gray-600">{formatDate(r.created_at)}</span>
                        )}
                      </div>
                      <p className="text-[13px] text-gray-400 group-hover:text-gray-300 line-clamp-2 leading-snug">
                        {highlightMatch(r.content.slice(0, 200), searchQuery)
                          .split(/(\*\*.*?\*\*)/)
                          .map((part, i) =>
                            part.startsWith("**") && part.endsWith("**") ? (
                              <mark key={i} className="bg-yellow-500/30 text-yellow-200 rounded px-0.5">
                                {part.slice(2, -2)}
                              </mark>
                            ) : (
                              <span key={i}>{part}</span>
                            )
                          )}
                      </p>
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {!searching && searchQuery.trim() && searchResults.length === 0 && (
              <p className="text-xs text-gray-600 mt-2 pl-1">No messages found.</p>
            )}
          </div>
        </div>
      )}

      <MessageList
        messages={messages}
        savedMemories={savedMemories}
        planChanges={planChanges}
        profileProposals={profileProposals}
        streamingIndex={streamingIndex}
        stopping={stopping}
        highlightedId={highlightedId}
        hasOlderMessages={hasOlderMessages}
        loadingOlder={loadingOlder}
        onLoadOlder={loadOlderMessages}
        scrollContainerRef={scrollContainerRef}
        bottomRef={bottomRef}
        mode={mode}
        theme={theme}
      />

      {/* Input */}
      <div className="px-3 sm:px-4 pb-3 sm:pb-6 pt-3 sm:pt-5 border-t border-gray-800/60">
        <div className="max-w-3xl mx-auto">
          {sendError && <p role="alert" className="text-sm text-amber-300 mb-2">{sendError}</p>}

          {/* Activity picker */}
          {activityPickerOpen && (
            <div className="mb-2 rounded-xl border border-gray-700/60 bg-gray-800 overflow-hidden">
              <div className="flex items-center justify-between gap-2 px-3 py-2 border-b border-gray-700/60">
                <span className="text-xs text-gray-500">{formatSyncFreshness(lastSyncAt)}</span>
                <button
                  onClick={syncNowFromPicker}
                  disabled={pickerSyncing}
                  className="text-xs text-gray-400 hover:text-gray-200 disabled:opacity-50 transition-colors"
                >
                  {pickerSyncing ? "Syncing…" : "Sync now"}
                </button>
              </div>
              <div className="px-3 py-2 border-b border-gray-700/60">
                <input
                  type="text"
                  value={pickerQuery}
                  onChange={(e) => setPickerQuery(e.target.value)}
                  placeholder="Search activities by name or date…"
                  className="w-full bg-gray-900 border border-gray-700/60 rounded-lg px-3 py-1.5 text-sm text-gray-100 placeholder-gray-500 focus:outline-none"
                />
              </div>
              <div className="max-h-56 overflow-y-auto">
                {pickerLoading && (
                  <p className="px-3 py-3 text-sm text-gray-500">Loading activities…</p>
                )}
                {!pickerLoading && pickerActivities && pickerActivities.length === 0 && (
                  <p className="px-3 py-3 text-sm text-gray-500">No activities found. Try syncing.</p>
                )}
                {!pickerLoading && pickerActivities && pickerFiltered(pickerActivities, pickerQuery).map((a, i) => (
                  <button
                    key={a.id}
                    onClick={() => attachActivity(a)}
                    disabled={attachedActivities.some((x) => x.id === a.id)}
                    className="w-full text-left px-3 py-2 hover:bg-gray-700/60 disabled:opacity-40 disabled:cursor-not-allowed transition-colors flex items-center justify-between gap-2"
                  >
                    <span className="text-sm text-gray-200 truncate">
                      {i === 0 && !pickerQuery ? "Most recent: " : ""}
                      {a.name || "Untitled"}
                    </span>
                    <span className="text-xs text-gray-500 shrink-0">
                      {a.date || "?"}{a.deep_dive_report ? " · deep dive" : ""}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Attached activity chips */}
          {attachedActivities.length > 0 && (
            <div className="flex flex-wrap gap-2 mb-2">
              {attachedActivities.map((a) => (
                <div key={a.id} className="relative flex items-center gap-1.5 bg-gray-800 border border-gray-700/60 rounded-xl px-2.5 py-1.5 text-xs text-gray-300">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" className="text-gray-400 shrink-0">
                    <path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/>
                  </svg>
                  <span className="max-w-[160px] truncate">
                    {a.name} ({a.date}){a.hasDeepDive ? " · deep dive included" : ""}
                  </span>
                  <button
                    onClick={() => removeAttachedActivity(a.id)}
                    className="ml-0.5 text-gray-500 hover:text-gray-200 transition-colors"
                    aria-label="Remove attached activity"
                  >
                    <svg width="10" height="10" viewBox="0 0 10 10" fill="none">
                      <path d="M1 1l8 8M9 1L1 9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                    </svg>
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* File preview strip */}
          {attachedFiles.length > 0 && (
            <div className="flex flex-wrap gap-2 mb-2">
              {attachedFiles.map((file, i) => (
                <div key={i} className="relative flex items-center gap-1.5 bg-gray-800 border border-gray-700/60 rounded-xl px-2.5 py-1.5 text-xs text-gray-300">
                  {previewUrls[i] ? (
                    <img src={previewUrls[i]} alt={file.name} className="w-8 h-8 object-cover rounded-lg" />
                  ) : (
                    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" className="text-gray-400 shrink-0">
                      <path d="M8 1H3a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V5L8 1Z" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round"/>
                      <path d="M8 1v4h4" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round"/>
                    </svg>
                  )}
                  <span className="max-w-[120px] truncate">{file.name}</span>
                  <button
                    onClick={() => removeAttachment(i)}
                    className="ml-0.5 text-gray-500 hover:text-gray-200 transition-colors"
                    aria-label="Remove attachment"
                  >
                    <svg width="10" height="10" viewBox="0 0 10 10" fill="none">
                      <path d="M1 1l8 8M9 1L1 9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                    </svg>
                  </button>
                </div>
              ))}
            </div>
          )}

          <div className="relative">
            {/* Hidden file input */}
            {supportsAttachments && (
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept="image/*,.txt,.csv,.gpx"
                className="hidden"
                onChange={handleFileChange}
              />
            )}

            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
              }}
              onKeyDown={onKeyDown}
              placeholder="Message your coach…"
              disabled={streamingIndex !== null}
              className={`block w-full resize-none rounded-2xl bg-gray-800 border border-gray-700/60 py-3.5 pr-12 sm:pr-14 text-[15px] text-gray-100 placeholder-gray-500 max-sm:placeholder:text-sm placeholder:whitespace-nowrap focus:outline-none focus:ring-1 ${theme.accentFocus} disabled:opacity-50 transition-colors leading-relaxed ${supportsAttachments ? "pl-20 sm:pl-[5.5rem]" : "pl-12"}`}
              style={{ minHeight: MIN_INPUT_HEIGHT }}
            />

            {/* Left-side attach buttons — grouped in a flex row so spacing stays
                consistent regardless of how many buttons are in it. An activity is sent as text,
                so its button shows for every provider; files only where the provider takes them. */}
            <div className="absolute left-2.5 bottom-2.5 flex items-center gap-1">
                <button
                  onClick={toggleActivityPicker}
                  disabled={streamingIndex !== null}
                  title="Attach an activity's stats and analysis"
                  className={`w-8 h-8 rounded-xl flex items-center justify-center disabled:opacity-30 disabled:cursor-not-allowed transition-all ${
                    activityPickerOpen ? `${theme.accentBg} ${theme.accentClass}` : "text-gray-500 hover:text-gray-300 hover:bg-gray-700"
                  }`}
                >
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
                    <path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"/>
                  </svg>
                </button>

                {supportsAttachments && (
                <button
                  onClick={() => fileInputRef.current?.click()}
                  disabled={streamingIndex !== null}
                  title="Attach image or file"
                  className="w-8 h-8 rounded-xl text-gray-500 hover:text-gray-300 hover:bg-gray-700 flex items-center justify-center disabled:opacity-30 disabled:cursor-not-allowed transition-all"
                >
                  <svg width="15" height="15" viewBox="0 0 15 15" fill="none">
                    <path
                      d="M13.5 7.5 7.5 13.5A4.5 4.5 0 0 1 1 7L7.5 1A3 3 0 0 1 12 5.5L5.5 12A1.5 1.5 0 0 1 3.5 10L9 4.5"
                      stroke="currentColor"
                      strokeWidth="1.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>
                )}
              </div>

            {/* Send / Stop button */}
            <button
              onClick={streamingIndex !== null ? stop : send}
              aria-label={streamingIndex !== null ? (stopping ? "Stopping…" : "Stop") : "Send"}
              title={streamingIndex !== null ? (stopping ? "Stopping…" : "Stop generating") : "Send message"}
              disabled={
                stopping ||
                (streamingIndex === null && !input.trim() && attachedFiles.length === 0 && attachedActivities.length === 0)
              }
              className={`absolute right-2.5 bottom-2.5 w-8 h-8 rounded-xl ${theme.accentButton} text-white flex items-center justify-center disabled:opacity-30 disabled:cursor-not-allowed transition-all`}
            >
              {streamingIndex !== null ? (
                stopping ? (
                  <Spinner className="w-3.5 h-3.5" />
                ) : (
                  <span className="text-xs leading-none">■</span>
                )
              ) : (
                <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
                  <path
                    d="M7 12V2M7 2L3 6M7 2L11 6"
                    stroke="currentColor"
                    strokeWidth="1.75"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              )}
            </button>
          </div>
        </div>
        <p className="hidden sm:block text-center text-xs text-gray-700 mt-2">
          Enter to send · Shift+Enter for new line{supportsAttachments ? " · Attach images & files" : ""}
        </p>
      </div>
    </div>
  );
}
