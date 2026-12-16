import { useEffect, useRef, useState } from "react";
import { clockTimeOf, minutesOfDay } from "../dates";
import type { WaterEntry, WaterTarget } from "../types";

// A chart of the day's water against its target, read down through the day as the entry list
// beside it is: time runs down the side from the target's start, litres run across. The recorded
// total descends as a staircase, one step per entry, and the expected amount as a straight dashed
// line that reaches the target at its end and stays flat after it, so a total behind the target
// lies under that line and one ahead of it over it. A short mark at the staircase's last minute
// spans the gap between the two. The chart takes the full height of the space it is given.
// Building blocks: waterChartModel turns the entries into both lines in minutes and cc;
// WaterChart scales them into an SVG.

// Minutes are counted from the day's midnight, so an entry after the next midnight lies past 1440.
type Point = [minute: number, cc: number];

export interface WaterChartModel {
  // The time axis: the target's start up to the latest of its end, the last entry, and, on
  // today, the current minute.
  fromMin: number;
  toMin: number;
  // The litres axis ends a whole litre past the larger of the total and the target.
  maxCc: number;
  actual: Point[];
  expected: Point[];
}

// The cc the day should hold at a minute of the day: none before start, all of the target from
// end, and in between in proportion to the minutes elapsed, rounded to the cc.
export function expectedCcAt(minute: number, target: WaterTarget): number {
  const start = minutesOfDay(target.start);
  const share = Math.min(Math.max((minute - start) / (minutesOfDay(target.end) - start), 0), 1);
  return Math.round(target.cc * share);
}

const MINUTES_PER_DAY = 1440;
const MS_PER_DAY = 86_400_000;

function minuteOfDay(at: string, date: string): number {
  const dayOffset = (Date.parse(at.slice(0, 10)) - Date.parse(date)) / MS_PER_DAY;
  return dayOffset * MINUTES_PER_DAY + minutesOfDay(clockTimeOf(at));
}

// Entries arrive oldest first. Those recorded before the start count in the staircase's first
// step. An earlier day still open is drawn to the axis's end whatever the clock reads.
export function waterChartModel(entries: WaterEntry[], target: WaterTarget, date: string,
                                now: Date, isToday: boolean): WaterChartModel {
  const fromMin = minutesOfDay(target.start);
  const endMin = minutesOfDay(target.end);
  const timed = entries.map((entry) => ({ minute: minuteOfDay(entry.at, date), cc: entry.cc }));
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const toMin = Math.max(endMin, ...timed.map((t) => t.minute), ...(isToday ? [nowMin] : []));
  const lastMin = isToday ? Math.max(nowMin, fromMin) : toMin;

  let total = timed.filter((t) => t.minute <= fromMin).reduce((sum, t) => sum + t.cc, 0);
  const actual: Point[] = [[fromMin, total]];
  for (const t of timed.filter((t) => t.minute > fromMin)) {
    actual.push([t.minute, total]);
    total += t.cc;
    actual.push([t.minute, total]);
  }
  if (lastMin > actual[actual.length - 1][0]) actual.push([lastMin, total]);

  const expected: Point[] = [[fromMin, 0], [endMin, target.cc]];
  if (toMin > endMin) expected.push([toMin, target.cc]);
  const maxCc = (Math.floor(Math.max(total, target.cc) / 1000) + 1) * 1000;
  return { fromMin, toMin, maxCc, actual, expected };
}

const WIDTH = 130;
// Keeps a short list's chart readable; a longer list stretches it.
const MIN_HEIGHT = 240;
const PAD = { left: 34, right: 8, top: 18, bottom: 8 };
// The time axis's notch steps, finest first, and the least room between two notches' labels.
const TIME_TICK_STEPS_MIN = [60, 120, 180];
const MIN_TICK_GAP_PX = 40;

// The finest notch step whose notches stand at least MIN_TICK_GAP_PX apart on a time axis
// plotHeight pixels tall spanning spanMin minutes; the coarsest step when none does.
export function timeTickMinutes(plotHeight: number, spanMin: number): number {
  const fits = TIME_TICK_STEPS_MIN.find((step) => plotHeight * step / spanMin >= MIN_TICK_GAP_PX);
  return fits ?? TIME_TICK_STEPS_MIN[TIME_TICK_STEPS_MIN.length - 1];
}

export function WaterChart({ entries, target, date, now, isToday }: {
  entries: WaterEntry[];
  target: WaterTarget;
  // The day the entries belong to, "YYYY-MM-DD".
  date: string;
  now: Date;
  isToday: boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(MIN_HEIGHT);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) =>
      setHeight(Math.max(MIN_HEIGHT, Math.floor(entry.contentRect.height))));
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);

  const model = waterChartModel(entries, target, date, now, isToday);
  const x = (cc: number) => PAD.left + (WIDTH - PAD.left - PAD.right) * cc / model.maxCc;
  const plotHeight = height - PAD.top - PAD.bottom;
  const spanMin = model.toMin - model.fromMin;
  const y = (minute: number) => PAD.top + plotHeight * (minute - model.fromMin) / spanMin;
  const path = (points: Point[]) => points.map(([m, cc]) => `${x(cc)},${y(m)}`).join(" ");

  const litres = Array.from({ length: model.maxCc / 1000 + 1 }, (_, i) => i);
  const times: number[] = [];
  const tickStep = timeTickMinutes(plotHeight, spanMin);
  for (let m = model.fromMin; m <= model.toMin; m += tickStep) times.push(m);
  const [lastMin, lastCc] = model.actual[model.actual.length - 1];
  const dueCc = expectedCcAt(lastMin, target);

  return (
    <div className="water-chart" ref={box} style={{ width: WIDTH, minHeight: MIN_HEIGHT }}>
      <svg role="img" aria-label="שתיה מול היעד"
           viewBox={`0 0 ${WIDTH} ${height}`} width={WIDTH} height={height}>
        {litres.map((l) => (
          <g key={`l${l}`}>
            <line className="grid" x1={x(l * 1000)} x2={x(l * 1000)} y1={PAD.top}
                  y2={height - PAD.bottom} />
            <text className="tick" x={x(l * 1000)} y={PAD.top - 6} textAnchor="middle">{l}</text>
          </g>
        ))}
        {times.map((m) => (
          <g key={`t${m}`}>
            <line className="grid" x1={PAD.left} x2={WIDTH - PAD.right} y1={y(m)} y2={y(m)} />
            <text className="tick" x={PAD.left - 4} y={y(m) + 4} textAnchor="end">
              {clockLabel(m)}
            </text>
          </g>
        ))}
        <polyline className="expected" points={path(model.expected)} />
        <polyline className="actual" points={path(model.actual)} />
        <line className="gap" x1={x(lastCc)} x2={x(dueCc)} y1={y(lastMin)} y2={y(lastMin)} />
        <circle className="now" cx={x(lastCc)} cy={y(lastMin)} r={3.5} />
      </svg>
    </div>
  );
}

function clockLabel(minute: number): string {
  const ofDay = minute % MINUTES_PER_DAY;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(Math.floor(ofDay / 60))}:${pad(ofDay % 60)}`;
}
