import { useState } from "react";
import { formatRpe, RPE_SCALE, rpeLabel } from "./types";

interface Props {
  value: number | null;
  onChange: (next: number | null) => Promise<void> | void;
  saving?: boolean;
  saved?: boolean;
  error?: string | null;
  compact?: boolean;
}

function pillClass(n: number, selected: boolean): string {
  if (!selected) {
    return "bg-gray-800/80 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200";
  }
  if (n <= 3) return "bg-emerald-500/20 border-emerald-400 text-emerald-200 font-semibold";
  if (n <= 6) return "bg-sky-500/20 border-sky-400 text-sky-200 font-semibold";
  if (n <= 8) return "bg-amber-500/20 border-amber-400 text-amber-200 font-semibold";
  return "bg-red-500/20 border-red-400 text-red-200 font-semibold";
}

/** 1-tap 1–10 session RPE picker. Clicking the active value clears it. */
export default function RpeSelector({
  value,
  onChange,
  saving = false,
  saved = false,
  error = null,
  compact = false,
}: Props) {
  const [hovered, setHovered] = useState<number | null>(null);
  const rounded = value != null ? Math.round(value) : null;
  const activeForLabel = hovered ?? rounded;

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-gray-400">
          Session RPE (1–10)
          {activeForLabel != null && (
            <span className="ml-2 font-normal text-gray-300">
              {hovered != null ? hovered : formatRpe(value)} · {rpeLabel(activeForLabel)}
            </span>
          )}
        </span>
        <span className="text-xs">
          {saving && <span className="text-gray-500">Saving…</span>}
          {!saving && saved && <span className="text-green-400">Saved</span>}
          {!saving && error && (
            <span role="alert" className="text-red-400">
              {error}
            </span>
          )}
        </span>
      </div>
      <div
        className="grid grid-cols-10 gap-1"
        role="group"
        aria-label="Session RPE from 1 to 10"
      >
        {RPE_SCALE.map((item) => {
          const isSelected = rounded === item.value;
          return (
            <button
              key={item.value}
              type="button"
              disabled={saving}
              aria-pressed={isSelected}
              aria-label={`${item.value} — ${item.label}`}
              title={`${item.value} — ${item.label}${isSelected ? " (click to clear)" : ""}`}
              onMouseEnter={() => setHovered(item.value)}
              onMouseLeave={() => setHovered(null)}
              onClick={() => onChange(isSelected ? null : item.value)}
              className={`rounded border transition-colors disabled:opacity-50 ${
                compact ? "py-0.5 text-[11px]" : "py-1.5 text-xs"
              } ${pillClass(item.value, isSelected)}`}
            >
              {item.value}
            </button>
          );
        })}
      </div>
    </div>
  );
}
