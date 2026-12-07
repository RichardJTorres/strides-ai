import { useEffect, useState } from "react";
import Button from "../../ui/Button";
import { formatDate } from "../../ui/format";
import { Notice } from "../../ui/states";
import { deleteOps, travelDays, travelEntriesOn, travelOps, travelSummary } from "./entryOps";
import { rangeLength } from "./grid";
import NoTrainingCheckbox from "./NoTrainingCheckbox";
import type { CalendarOp, DateRange, Plan } from "./types";
import { useBulkWrite } from "./useBulkWrite";

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

interface Props {
  range: DateRange;
  plan: Plan;
  blockedDays: string[];
  setBlocked: (dates: string[], blocked: boolean) => void;
  reloadPlan: () => Promise<void>;
  onGenerate: () => void;
  onClose: () => void;
}

/**
 * What can be done with a Shift-clicked date range: generate a plan, add or remove travel, block
 * or unblock the days. It stays mounted while the range is adjusted, so a half-typed travel form
 * survives another Shift-click.
 */
export default function RangePanel({
  range, plan, blockedDays, setBlocked, reloadPlan, onGenerate, onClose,
}: Props) {
  const [adding, setAdding] = useState(false);
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [noTraining, setNoTraining] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "info" | "error"; text: string } | null>(null);
  const bulk = useBulkWrite();

  // Neither a confirmation nor a result carries over to a different selection.
  useEffect(() => {
    setConfirmingRemove(false);
    setMessage(null);
  }, [range.start, range.end]);

  const { days, error: rangeError } = travelDays(range.start, range.end);
  const travel = travelEntriesOn(plan, days);
  const blockedCount = days.filter(d => blockedDays.includes(d)).length;
  const count = rangeLength(range);

  const write = async (ops: CalendarOp[], failure: string, done: () => void) => {
    setBusy(true);
    setMessage(null);
    try {
      if (ops.length) await bulk(ops);
      done();
      await reloadPlan();
    } catch (e) {
      // Show what the calendar actually holds; the form keeps what was typed.
      await reloadPlan();
      setMessage({ tone: "error", text: `${failure} ${e instanceof Error ? e.message : ""}`.trim() });
    } finally {
      setBusy(false);
    }
  };

  const addTravel = () => {
    const ops = travelOps(days, { title, notes }, plan);
    const skipped = days.length - ops.length;
    return write(ops, "Couldn't add the travel.", () => {
      if (noTraining) setBlocked(days, true);
      setAdding(false);
      setTitle("");
      setNotes("");
      setNoTraining(false);
      setMessage(ops.length
        ? {
          tone: "success",
          text: `Added travel on ${plural(ops.length, "day")}.${skipped ? ` ${plural(skipped, "day")} already had it.` : ""}`,
        }
        : { tone: "info", text: "Those days already have this travel." });
    });
  };

  const removeTravel = () => write(deleteOps(travel), "Couldn't remove the travel.", () => {
    setConfirmingRemove(false);
    setMessage({
      tone: "success",
      text: `Removed ${plural(travel.length, "travel entry", "travel entries")}.${blockedCount ? " Blocked days are still blocked." : ""}`,
    });
  });

  const field = "w-full text-sm bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-gray-200";
  const heading = "text-xs font-semibold text-gray-400 uppercase tracking-wider";

  return (
    <div className="p-4 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold text-gray-200">{plural(count, "day")} selected</div>
          <div className="text-xs text-gray-500">{formatDate(range.start)} → {formatDate(range.end)}</div>
        </div>
        <button
          onClick={onClose}
          aria-label="Clear selection"
          className="text-gray-500 hover:text-gray-300 text-xl leading-none"
        >×</button>
      </div>
      <Button className="w-full" onClick={onGenerate}>Generate plan for selection</Button>

      {message && <Notice tone={message.tone}>{message.text}</Notice>}

      {rangeError ? (
        <Notice tone="warning">{rangeError} Select fewer days to change travel or blocked days.</Notice>
      ) : (
        <>
          <div className="space-y-2">
            <h4 className={heading}>Travel</h4>
            {adding ? (
              <div className="space-y-2">
                <div>
                  <label className="text-xs text-gray-500 mb-1 block" htmlFor="range-travel-label">Label</label>
                  <input
                    id="range-travel-label"
                    type="text"
                    autoFocus
                    value={title}
                    placeholder="e.g. Work trip to Denver"
                    onChange={e => setTitle(e.target.value)}
                    className={field}
                  />
                </div>
                <div>
                  <label className="text-xs text-gray-500 mb-1 block" htmlFor="range-travel-notes">Notes (optional)</label>
                  <textarea
                    id="range-travel-notes"
                    rows={2}
                    value={notes}
                    onChange={e => setNotes(e.target.value)}
                    className={`${field} resize-none`}
                  />
                </div>
                <NoTrainingCheckbox checked={noTraining} onChange={setNoTraining} />
                <div className="flex gap-2">
                  <Button className="flex-1" onClick={addTravel} loading={busy}>
                    Add to {plural(count, "day")}
                  </Button>
                  <Button variant="secondary" className="flex-1" onClick={() => setAdding(false)}>Cancel</Button>
                </div>
              </div>
            ) : confirmingRemove && travel.length > 0 ? (
              <div className="space-y-2">
                <p className="text-xs text-gray-400 break-words">Removes: {travelSummary(travel)}</p>
                <div className="flex gap-2">
                  <Button variant="danger" size="sm" onClick={removeTravel} loading={busy}>
                    Confirm: remove {travel.length}
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setConfirmingRemove(false)}>Cancel</Button>
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" size="sm" onClick={() => { setAdding(true); setMessage(null); }}>
                  Add travel
                </Button>
                {travel.length > 0 && (
                  <Button variant="ghost" size="sm" onClick={() => { setConfirmingRemove(true); setMessage(null); }}>
                    Remove travel ({travel.length})
                  </Button>
                )}
              </div>
            )}
          </div>

          <div className="space-y-2">
            <h4 className={heading}>Availability</h4>
            <p className="text-xs text-gray-500">{blockedCount} of {plural(count, "day")} blocked</p>
            <div className="flex flex-wrap gap-2">
              {blockedCount < days.length && (
                <Button variant="secondary" size="sm" onClick={() => setBlocked(days, true)}>Block days</Button>
              )}
              {blockedCount > 0 && (
                <Button variant="ghost" size="sm" onClick={() => setBlocked(days, false)}>Unblock days</Button>
              )}
            </div>
          </div>
        </>
      )}

      <p className="text-xs text-gray-600">
        Shift-click another day to adjust the range. Click a day or press Esc to clear it.
      </p>
    </div>
  );
}
