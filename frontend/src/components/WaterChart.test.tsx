import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WaterChart, timeTickMinutes, waterChartModel } from "./WaterChart";

const TARGET = { cc: 3000, start: "09:00", end: "21:00" };
const DATE = "2026-08-20";
const entry = (at: string, cc: number) => ({ id: at, at: `${at}:00+03:00`, cc });

describe("waterChartModel", () => {
  it("steps the total up at each entry, counting entries before the start from the start", () => {
    const model = waterChartModel(
      [entry("2026-08-20T07:30", 200), entry("2026-08-20T12:44", 600),
       entry("2026-08-20T19:42", 200)],
      TARGET, DATE, new Date("2026-08-20T20:00:00"), true);
    expect(model.fromMin).toBe(540);
    expect(model.toMin).toBe(1260);
    expect(model.maxCc).toBe(4000);
    expect(model.actual).toEqual([[540, 200], [764, 200], [764, 800], [1182, 800], [1182, 1000],
                                  [1200, 1000]]);
    expect(model.expected).toEqual([[540, 0], [1260, 3000]]);
  });

  it("stretches the time axis to an entry past midnight and holds the target flat after end", () => {
    const model = waterChartModel(
      [entry("2026-08-20T12:00", 500), entry("2026-08-21T00:30", 300)],
      TARGET, DATE, new Date("2026-08-21T01:00:00"), false);
    expect(model.toMin).toBe(1470);
    expect(model.actual).toEqual([[540, 0], [720, 0], [720, 500], [1470, 500], [1470, 800]]);
    expect(model.expected).toEqual([[540, 0], [1260, 3000], [1470, 3000]]);
  });

  it("keeps a litre of headroom past the larger of the total and the target", () => {
    const model = waterChartModel([entry("2026-08-20T10:00", 4200)], TARGET, DATE,
                                  new Date("2026-08-20T11:00:00"), true);
    expect(model.maxCc).toBe(5000);
  });
});

describe("timeTickMinutes", () => {
  it("notches every 3 hours while 2-hour notches would crowd", () => {
    expect(timeTickMinutes(214, 720)).toBe(180);
  });

  it("notches every 2 hours once the chart is tall enough to space them", () => {
    expect(timeTickMinutes(270, 720)).toBe(120);
  });

  it("notches every hour on a chart tall enough for that", () => {
    expect(timeTickMinutes(500, 720)).toBe(60);
  });
});

describe("WaterChart", () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

  const renderChart = () => render(
    <WaterChart entries={[entry("2026-08-20T12:44", 600)]} target={TARGET} date={DATE}
                now={new Date("2026-08-20T20:00:00")} isToday={true} />);
  const chart = () => screen.getByRole("img", { name: "שתיה מול היעד" });

  it("runs time down from the start hour at the top, as the entry list does", () => {
    renderChart();
    const yOf = (label: string) => Number(screen.getByText(label).getAttribute("y"));
    expect(yOf("09:00")).toBeLessThan(yOf("21:00"));
  });

  it("fills the height of the space beside the list", () => {
    vi.stubGlobal("ResizeObserver", class {
      constructor(private readonly callback: ResizeObserverCallback) {}
      observe(target: Element) {
        this.callback([{ target, contentRect: { height: 410 } } as ResizeObserverEntry],
                      this as unknown as ResizeObserver);
      }
      disconnect() {}
    });
    renderChart();
    expect(chart()).toHaveAttribute("height", "410");
  });
});
