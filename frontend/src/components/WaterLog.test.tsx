import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WaterLog } from "./WaterLog";

const AMOUNTS = [200, 300, 400, 500];
const ENTRIES = [
  { id: "a", at: "2026-08-20T09:40:00+03:00", cc: 500 },
  { id: "b", at: "2026-08-20T13:15:00+03:00", cc: 330 },
];

afterEach(cleanup);

function renderLog(overrides: Partial<Parameters<typeof WaterLog>[0]> = {}) {
  const props = { amountsCc: AMOUNTS, entries: ENTRIES, totalCc: 830, onAdd: vi.fn(),
                  onDelete: vi.fn(), pending: false, ...overrides };
  render(<WaterLog {...props} />);
  return props;
}

const toggle = () => screen.getByRole("button", { name: /רישום שתיה/ });
const openBar = () => fireEvent.click(toggle());
const openList = () => {
  openBar();
  fireEvent.click(screen.getByRole("button", { name: "רשימת השתיה" }));
};

describe("WaterLog", () => {
  it("shows the total in litres to one decimal beside the icon", () => {
    renderLog({ totalCc: 1230 });
    expect(toggle()).toHaveTextContent("1.2");
  });

  it("shows no figure while nothing is recorded", () => {
    renderLog({ entries: [], totalCc: 0 });
    expect(toggle()).toHaveTextContent("");
  });

  it("opens a bar of the configured amounts and a list control", () => {
    renderLog();
    expect(screen.queryByRole("button", { name: "500" })).toBeNull();
    openBar();
    expect(toggle()).toHaveAttribute("aria-expanded", "true");
    for (const cc of AMOUNTS) expect(screen.getByRole("button", { name: String(cc) })).toBeEnabled();
    expect(screen.getByRole("button", { name: "רשימת השתיה" })).toBeInTheDocument();
  });

  it("records the tapped amount and folds the bar", () => {
    const { onAdd } = renderLog();
    openBar();
    fireEvent.click(screen.getByRole("button", { name: "300" }));
    expect(onAdd).toHaveBeenCalledExactlyOnceWith(300);
    expect(screen.queryByRole("button", { name: "300" })).toBeNull();
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
  });

  it("holds the amounts while a recording is on its way", () => {
    renderLog({ pending: true });
    openBar();
    expect(screen.getByRole("button", { name: "500" })).toBeDisabled();
  });

  it("lists the entries with time and amount, each with a delete", () => {
    renderLog();
    openList();
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("09:40");
    expect(rows[0]).toHaveTextContent("500 סמ״ק");
    expect(rows[1]).toHaveTextContent("13:15");
    expect(within(rows[1]).getByRole("button", { name: "מחיקה" })).toBeInTheDocument();
  });

  it("deletes the entry whose delete control is tapped and keeps the list open", () => {
    const { onDelete } = renderLog();
    openList();
    fireEvent.click(within(screen.getAllByRole("listitem")[1]).getByRole("button", { name: "מחיקה" }));
    expect(onDelete).toHaveBeenCalledExactlyOnceWith("b");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("says so when the list has nothing to show", () => {
    renderLog({ entries: [], totalCc: 0 });
    openList();
    expect(screen.getByText("לא נרשמה שתיה")).toBeInTheDocument();
  });

  it("folds the bar and the list on Escape and on a press outside", () => {
    renderLog();
    openList();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("button", { name: "500" })).toBeNull();
    openBar();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("button", { name: "500" })).toBeNull();
  });
});
