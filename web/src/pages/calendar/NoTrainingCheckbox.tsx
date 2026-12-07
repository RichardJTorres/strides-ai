/** A travel entry alone is only context; this also marks the days as blocked. */
export default function NoTrainingCheckbox(
  { checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void },
) {
  return (
    <label className="flex items-start gap-2 cursor-pointer">
      <input
        type="checkbox"
        checked={checked}
        onChange={e => onChange(e.target.checked)}
        className="accent-gray-500 mt-0.5"
      />
      <span className="text-xs text-gray-400">
        No training these days
        <span className="block text-gray-500">
          Blocks them so the coach won't schedule workouts. Workouts already planned stay.
        </span>
      </span>
    </label>
  );
}
