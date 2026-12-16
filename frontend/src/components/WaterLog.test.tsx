import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WaterLog, expectedWaterCc } from "./WaterLog";

const AMOUNTS = [200, 300, 400, 500];
const TARGET = { cc: 3000, start: "09:00", end: "21:00" };
const ENTRIES = [
  { id: "a", at: "2026-08-20T09:40:00+03:00", cc: 500 },
  { id: "b", at: "2026-08-20T13:15:00+03:00", cc: 330 },
];

afterEach(cleanup);

function renderLog(overrides: Partial<Parameters<typeof WaterLog>[0]> = {}) {
  const props = { amountsCc: AMOUNTS, target: TARGET, date: "2026-08-20", isToday: true,
                  entries: ENTRIES, totalCc: 830, onAdd: vi.fn(), onDelete: vi.fn(), pending: false,
                  ...overrides };
  render(<WaterLog {...props} />);
  return props;
}

const toggle = () => screen.getByRole("button", { name: /רישום שתיה/ });
const openPanel = () => fireEvent.click(toggle());
const listControl = () => screen.getByRole("button", { name: "רשימת השתיה" });

describe("WaterLog", () => {
  it("shows the total in litres to one decimal beside the icon", () => {
    renderLog({ totalCc: 1230 });
    expect(toggle()).toHaveTextContent("1.2 ל׳");
  });

  it("shows no figure while nothing is recorded", () => {
    renderLog({ entries: [], totalCc: 0 });
    expect(toggle()).toHaveTextContent("");
  });

  it("opens a bar of the configured amounts with the day's list under it", () => {
    renderLog();
    expect(screen.queryByRole("button", { name: "500" })).toBeNull();
    openPanel();
    expect(toggle()).toHaveAttribute("aria-expanded", "true");
    for (const cc of AMOUNTS) expect(screen.getByRole("button", { name: String(cc) })).toBeEnabled();
    expect(listControl()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("records the tapped amount and keeps the bar and the list open", () => {
    const { onAdd } = renderLog();
    openPanel();
    fireEvent.click(screen.getByRole("button", { name: "300" }));
    expect(onAdd).toHaveBeenCalledExactlyOnceWith(300);
    expect(toggle()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "300" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("folds the list alone from the list control, and keeps it folded through a recording", () => {
    renderLog();
    openPanel();
    fireEvent.click(listControl());
    expect(screen.queryByRole("list")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "300" }));
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.getByRole("button", { name: "300" })).toBeInTheDocument();
  });

  it("holds the amounts while a recording is on its way", () => {
    renderLog({ pending: true });
    openPanel();
    expect(screen.getByRole("button", { name: "500" })).toBeDisabled();
  });

  it("lists the entries with time and amount, each with a delete", () => {
    renderLog();
    openPanel();
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("09:40");
    expect(rows[0]).toHaveTextContent("500 סמ״ק");
    expect(rows[1]).toHaveTextContent("13:15");
    expect(within(rows[1]).getByRole("button", { name: "מחיקה" })).toBeInTheDocument();
  });

  it("deletes the entry whose delete control is tapped and keeps the list open", () => {
    const { onDelete } = renderLog();
    openPanel();
    fireEvent.click(within(screen.getAllByRole("listitem")[1]).getByRole("button", { name: "מחיקה" }));
    expect(onDelete).toHaveBeenCalledExactlyOnceWith("b");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("charts the day's water against the target beside the list, folding with it", () => {
    renderLog();
    openPanel();
    expect(screen.getByRole("img", { name: "שתיה מול היעד" })).toBeInTheDocument();
    fireEvent.click(listControl());
    expect(screen.queryByRole("img", { name: "שתיה מול היעד" })).toBeNull();
  });

  it("says so when the list has nothing to show", () => {
    renderLog({ entries: [], totalCc: 0 });
    openPanel();
    expect(screen.getByText("לא נרשמה שתיה")).toBeInTheDocument();
  });

  it("folds the bar and the list on Escape and on a press outside", () => {
    renderLog();
    openPanel();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("button", { name: "500" })).toBeNull();
    openPanel();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("button", { name: "500" })).toBeNull();
  });
});

describe("expectedWaterCc", () => {
  const at = (hhmm: string) => new Date(`2026-08-20T${hhmm}:00`);

  it("expects nothing before the start hour", () => {
    expect(expectedWaterCc(at("08:59"), true, TARGET)).toBe(0);
  });

  it("expects the elapsed share of the span: a quarter of 3 litres at 12:00", () => {
    expect(expectedWaterCc(at("12:00"), true, TARGET)).toBe(750);
  });

  it("grows the expectation by the minute between hours", () => {
    expect(expectedWaterCc(at("12:30"), true, TARGET)).toBe(875);
  });

  it("expects the whole target from the end hour", () => {
    expect(expectedWaterCc(at("23:00"), true, TARGET)).toBe(3000);
  });

  it("holds an earlier open day to the whole target whatever the clock", () => {
    expect(expectedWaterCc(at("01:00"), false, TARGET)).toBe(3000);
  });
});

describe("WaterLog against the target", () => {
  // An earlier open day expects the whole 3000 cc, so the clock does not move the figures.
  it("paints the toggle and the bar's gap red while behind", () => {
    renderLog({ isToday: false, totalCc: 2650 });
    expect(toggle()).toHaveClass("behind");
    openPanel();
    const gap = screen.getByLabelText("הפרש מהיעד");
    expect(gap).toHaveTextContent("−350 סמ״ק");
    expect(gap).toHaveClass("behind");
  });

  it("paints the bar's gap green with a plus sign once the target is met", () => {
    renderLog({ isToday: false, totalCc: 3200 });
    expect(toggle()).not.toHaveClass("behind");
    openPanel();
    const gap = screen.getByLabelText("הפרש מהיעד");
    expect(gap).toHaveTextContent("+200 סמ״ק");
    expect(gap).toHaveClass("ahead");
  });
});

describe("WaterLog over time", () => {
  afterEach(() => { vi.useRealTimers(); });

  it("moves the gap as the minutes pass", () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(new Date("2026-08-20T12:00:00"));
    renderLog({ totalCc: 750 });
    openPanel();
    const gap = () => screen.getByLabelText("הפרש מהיעד");
    expect(gap()).toHaveTextContent("+0 סמ״ק");
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(gap()).toHaveTextContent("−4 סמ״ק");
    expect(toggle()).toHaveClass("behind");
  });
});
