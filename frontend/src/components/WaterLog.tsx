import { useEffect, useRef, useState } from "react";
import { clockTimeOf } from "../dates";
import type { WaterEntry, WaterTarget } from "../types";
import { Icon } from "./Icon";
import { WaterChart, expectedCcAt } from "./WaterChart";

// The tracker's water control: a toggle showing the day's recorded total, a bar of the amounts
// one tap records, and under the bar the day's entries, each deletable, beside a chart of the
// total against the target; the bar's list control folds both. Recording an amount leaves the bar and the list as they are, so several glasses
// are recorded in a row and each shows up in the list.
// Recording is optional; the total it builds is what the close's water answer may not go below.
// The total is measured against the day's target: the toggle turns red while it trails the amount
// expected by the current minute, and the bar opens with the gap in cc.
export function WaterLog({ amountsCc, target, date, isToday, entries, totalCc, onAdd, onDelete,
                           pending }: {
  // The amounts the bar offers, in cc (app.json's water.amounts_cc).
  amountsCc: number[];
  target: WaterTarget;
  // The day the entries belong to, "YYYY-MM-DD".
  date: string;
  // An earlier day still open is held to the full target.
  isToday: boolean;
  entries: WaterEntry[];
  totalCc: number;
  onAdd: (cc: number) => void;
  onDelete: (id: string) => void;
  // True while a recording or a deletion is round-tripping; the controls that would start
  // another wait it out, so a slow network cannot turn one tap into two entries.
  pending: boolean;
}) {
  const [open, setOpen] = useState<"closed" | "bar" | "list">("closed");
  // The bar floats over the tracker, so a press anywhere outside it and Escape are heard on the
  // document.
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open === "closed") return;
    const dismiss = (event: MouseEvent) => {
      if (!root.current!.contains(event.target as Node)) setOpen("closed");
    };
    const onEscape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen("closed"); };
    document.addEventListener("mousedown", dismiss);
    document.addEventListener("keydown", onEscape);
    return () => {
      document.removeEventListener("mousedown", dismiss);
      document.removeEventListener("keydown", onEscape);
    };
  }, [open]);

  // The expected amount grows by the minute, so the control redraws on that beat.
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  const gapCc = totalCc - expectedWaterCc(now, isToday, target);
  const behind = gapCc < 0;
  return (
    <div className="water-log" ref={root}>
      <button type="button" className={`glyph water-toggle${behind ? " behind" : ""}`}
              aria-label={behind ? "רישום שתיה, מתחת ליעד" : "רישום שתיה"}
              aria-expanded={open !== "closed"}
              onClick={() => setOpen(open === "closed" ? "list" : "closed")}>
        <Icon name="water" />
        {totalCc > 0 && <span className="water-total">{(totalCc / 1000).toFixed(1)} ל׳</span>}
      </button>
      {open !== "closed" && (
        <div className="water-panel">
          <div className="water-bar" role="group" aria-label="כמות בסמ״ק">
            <span className={`water-gap ${behind ? "behind" : "ahead"}`}
                  aria-label="הפרש מהיעד">
              <bdi>{behind ? "−" : "+"}{Math.abs(gapCc)}</bdi> סמ״ק
            </span>
            {amountsCc.map((cc) => (
              <button key={cc} type="button" className="secondary compact" disabled={pending}
                      onClick={() => onAdd(cc)}>
                {cc}
              </button>
            ))}
            <button type="button" className="glyph" aria-label="רשימת השתיה"
                    aria-expanded={open === "list"}
                    onClick={() => setOpen(open === "list" ? "bar" : "list")}>
              <Icon name="list" />
            </button>
          </div>
          {open === "list" && (
            <div className="water-body">
              {entries.length === 0 ? (
                <p className="water-empty">לא נרשמה שתיה</p>
              ) : (
                <ul className="water-entries">
                  {entries.map((entry) => (
                    <li key={entry.id}>
                      <span>{clockTimeOf(entry.at)}</span>
                      <span>{entry.cc} סמ״ק</span>
                      <button type="button" className="glyph" aria-label="מחיקה"
                              disabled={pending} onClick={() => onDelete(entry.id)}>
                        <Icon name="remove" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <WaterChart entries={entries} target={target} date={date} now={now}
                          isToday={isToday} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// The cc the day's total should have reached by now. An earlier day is past its end whatever the
// clock reads.
export function expectedWaterCc(now: Date, isToday: boolean, target: WaterTarget): number {
  return expectedCcAt(isToday ? now.getHours() * 60 + now.getMinutes() : Infinity, target);
}
