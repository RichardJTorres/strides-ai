import { useTheme } from "./theme";

export interface ToggleOption<T extends string | number> {
  id: T;
  label: string;
}

/** Segmented button toggle styled with the active coaching mode's accent. */
export default function Toggle<T extends string | number>({
  options,
  value,
  onChange,
  label,
}: {
  options: ToggleOption<T>[];
  value: T;
  onChange: (v: T) => void;
  label: string;
}) {
  const theme = useTheme();
  return (
    <div role="group" aria-label={label} className="flex gap-1">
      {options.map((o) => (
        <button
          key={String(o.id)}
          type="button"
          aria-pressed={value === o.id}
          onClick={() => onChange(o.id)}
          className={`px-2.5 py-0.5 text-xs rounded-md border transition-colors ${
            value === o.id
              ? `${theme.accentBg} ${theme.accentClass} ${theme.accentBorder} font-medium`
              : "text-gray-400 border-gray-700 hover:bg-gray-800 hover:text-gray-200"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
