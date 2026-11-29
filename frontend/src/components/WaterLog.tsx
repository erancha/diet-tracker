import { useEffect, useRef, useState } from "react";
import { clockTimeOf } from "../dates";
import type { WaterEntry } from "../types";
import { Icon } from "./Icon";

// The tracker's water control: a toggle showing the day's recorded total, a bar of the amounts
// one tap records, and the day's entries behind the bar's list control, each deletable.
// Recording is optional; the total it builds is what the close's water answer may not go below.
export function WaterLog({ amountsCc, entries, totalCc, onAdd, onDelete, pending }: {
  // The amounts the bar offers, in cc (app.json's water.amounts_cc).
  amountsCc: number[];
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

  return (
    <div className="water-log" ref={root}>
      <button type="button" className="glyph water-toggle" aria-label="רישום שתיה"
              aria-expanded={open !== "closed"}
              onClick={() => setOpen(open === "closed" ? "bar" : "closed")}>
        <Icon name="water" />
        {totalCc > 0 && <span className="water-total">{(totalCc / 1000).toFixed(1)}</span>}
      </button>
      {open !== "closed" && (
        <div className="water-panel">
          <div className="water-bar" role="group" aria-label="כמות בסמ״ק">
            {amountsCc.map((cc) => (
              <button key={cc} type="button" className="secondary compact" disabled={pending}
                      onClick={() => { onAdd(cc); setOpen("closed"); }}>
                {cc}
              </button>
            ))}
            <button type="button" className="glyph" aria-label="רשימת השתיה"
                    aria-expanded={open === "list"}
                    onClick={() => setOpen(open === "list" ? "bar" : "list")}>
              <Icon name="list" />
            </button>
          </div>
          {open === "list" && (entries.length === 0 ? (
            <p className="water-empty">לא נרשמה שתיה</p>
          ) : (
            <ul className="water-entries">
              {entries.map((entry) => (
                <li key={entry.id}>
                  <span>{clockTimeOf(entry.at)}</span>
                  <span>{entry.cc} סמ״ק</span>
                  <button type="button" className="glyph" aria-label="מחיקה" disabled={pending}
                          onClick={() => onDelete(entry.id)}>
                    <Icon name="remove" />
                  </button>
                </li>
              ))}
            </ul>
          ))}
        </div>
      )}
    </div>
  );
}
