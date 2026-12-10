import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Landing } from "./Landing";

const SIGN_IN = "התחברות עם Google";
const WHY = "למה להתחבר עם Google?";
const CLOSE_WHY = "סגירת ההסבר";

describe("Landing", () => {
  it("opens on the tab's icon, the product name, the tagline and the build", () => {
    const { container } = render(<Landing onSignIn={() => {}} chatAvailable />);

    const heading = screen.getByRole("heading", { name: "מעקב תזונה AI" });
    expect(heading).toHaveClass("app-heading");
    expect(heading.querySelector("img.app-icon")).toHaveAttribute("src", "favicon.svg");
    expect(container.querySelector(".app-tagline")).toHaveTextContent(
      "יומן ארוחות בלי ספירת קלוריות",
    );
    expect(container.querySelector(".app-version")).toHaveTextContent(
      /^גירסה \d+\.\d+\.\d+, \d{2}\/\d{2}\/\d{4}$/,
    );
  });

  it("pitches the four habits with their reminders, then the chat, then three numbered steps", () => {
    const { container } = render(<Landing onSignIn={() => {}} chatAvailable />);

    const pitch = [...container.querySelectorAll(".landing-pitch")];
    expect(pitch).toHaveLength(2);
    expect(pitch[0]).toHaveTextContent(/שכפ"צ.*עם תזכורת במייל כשיום לא נסגר ולשקילה השבועית\./);
    expect(pitch[1]).toHaveTextContent(/מה לאכול בארוחה הבאה/);
    const steps = [...container.querySelectorAll(".landing-steps > li")];
    expect(steps.map((step) => step.querySelector("strong")?.textContent)).toEqual([
      "רושמים כל ארוחה כשאוכלים אותה",
      "סוגרים את היום",
      "רואים את ההתקדמות",
    ]);
  });

  it("withholds the chat where no answering service is configured", async () => {
    const { container } = render(<Landing onSignIn={() => {}} chatAvailable={false} />);

    expect(container.querySelectorAll(".landing-pitch")).toHaveLength(1);
    expect(screen.queryByText(/עוזר AI/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "יותר" }));

    expect(screen.queryByText(/צ'אט/)).not.toBeInTheDocument();
  });

  it("adds the details, the four habits' targets among them, from the more toggle", async () => {
    const { container } = render(<Landing onSignIn={() => {}} chatAvailable />);
    const more = screen.getByRole("button", { name: "יותר" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(container.querySelector(".landing-card > .landing-details")).not.toBeInTheDocument();

    await userEvent.click(more);

    const details = container.querySelector(".landing-card > .landing-details")!;
    expect(details).toHaveTextContent(/2\.5 ליטר/);
    expect(details).toHaveTextContent(/עד 12 שעות/);
    expect(screen.getByRole("link", { name: "פחמימות / קמחים / סוכרים" }))
      .toHaveAttribute("href", "carb-grades.html");
    // The details sit before the toggle, which reads as the way to fold them while they show.
    const less = screen.getByRole("button", { name: "פחות" });
    expect(less).toHaveAttribute("aria-expanded", "true");
    expect(details.compareDocumentPosition(less) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();

    await userEvent.click(less);

    expect(container.querySelector(".landing-card > .landing-details")).not.toBeInTheDocument();
  });

  it("opening the sign-in explanation folds the details back", async () => {
    render(<Landing onSignIn={() => {}} chatAvailable />);
    const more = screen.getByRole("button", { name: "יותר" });
    fireEvent.click(more);
    fireEvent.click(document.querySelector(".sign-in-why") as HTMLElement);
    expect(document.querySelector(".landing-card > .landing-details")).toBeNull();
    expect(more).toHaveAttribute("aria-expanded", "false");
  });

  it("links to the demo, the WhatsApp invite and the source under the card", () => {
    const { container } = render(<Landing onSignIn={() => {}} chatAvailable />);

    const footer = container.querySelector("main.landing > footer.landing-links")!;
    const links = [...footer.querySelectorAll("a")];
    expect(links.map((link) => link.textContent)).toEqual([
      "▶️הדגמה", "💬הזמנת חברים ב-WhatsApp", "קוד המקור ב-GitHub",
    ]);
    const [demo, invite, source] = links;
    expect(demo).toHaveAttribute("href", "demo.html");
    expect(demo).toHaveAttribute("rel", "opener");
    expect(demo.querySelector(".link-mark")).toHaveAttribute("aria-hidden", "true");
    expect(invite.getAttribute("href")).toMatch(/^https:\/\/wa\.me\/\?text=/);
    expect(invite.getAttribute("href")).toContain(encodeURIComponent("קיבלתי המלצה"));
    expect(invite).toHaveAttribute("rel", "noreferrer");
    expect(source).toHaveAttribute("href", "https://github.com/erancha/diet-tracker");
    expect(source).toHaveAttribute("rel", "noreferrer");
    for (const link of links) expect(link).toHaveAttribute("target", "_blank");
  });

  it("signs in through the handler it is given, from our own Google button", async () => {
    const onSignIn = vi.fn();
    render(<Landing onSignIn={onSignIn} chatAvailable />);

    const button = screen.getByRole("button", { name: SIGN_IN });
    expect(button).toHaveClass("sign-in-button");
    expect(button.querySelector(".sign-in-mark")).toHaveTextContent("G");
    await userEvent.click(button);

    expect(onSignIn).toHaveBeenCalledOnce();
  });
});

describe("Landing's explanation of signing in with Google", () => {
  it("stays closed until asked for", () => {
    render(<Landing onSignIn={() => {}} chatAvailable />);

    expect(screen.getByRole("button", { name: WHY })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(/בטוחה ונוחה יותר/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: CLOSE_WHY })).not.toBeInTheDocument();
  });

  it("opens under the sign-in button with four points and the link to Google", async () => {
    const { container } = render(<Landing onSignIn={() => {}} chatAvailable />);
    const toggle = screen.getByRole("button", { name: WHY });
    const signIn = screen.getByRole("button", { name: SIGN_IN });
    expect(signIn.compareDocumentPosition(toggle) & Node.DOCUMENT_POSITION_FOLLOWING)
      .toBeTruthy();

    await userEvent.click(toggle);

    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(container.querySelector(".sign-in")).toHaveClass("sign-in-open");
    expect(screen.getByText("בטוחה ונוחה יותר").tagName).toBe("STRONG");
    const points = [...container.querySelectorAll(".sign-in-why-text .landing-details li")];
    expect(points).toHaveLength(4);
    expect(points[0]).toHaveTextContent(
      "ההתחברות מאושרת על ידי Google.\u200F Google מוסרת לאפליקציה"
        + " רק אימות לגבי הזהות שלכם, ללא גישה לנתונים שלכם (מיילים, אנשי קשר ועוד).",
    );
    expect(points[1]).toHaveTextContent("אפשר לנתק את האפליקציה בכל רגע, בהגדרות חשבון Google שלכם.");
    expect(points[2]).toHaveTextContent("האפליקציה לא שומרת סיסמאות בכלל.");
    expect(points.map((point) => point.querySelector("strong"))).not.toContain(null);
    // The link says it opens a new tab, so nobody takes it for the way to close the explanation.
    const link = screen.getByRole("link", { name: "ההסבר המלא של Google (נפתח בכרטיסייה חדשה)" });
    expect(link).toHaveAttribute("href", "https://support.google.com/accounts/answer/12921417");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });

  it("closes from its close button, returning focus to the toggle", async () => {
    const { container } = render(<Landing onSignIn={() => {}} chatAvailable />);
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    const toggle = screen.getByRole("button", { name: WHY });

    await userEvent.click(toggle);
    // Opening scrolls down to the explanation's last line.
    expect(scroll).toHaveBeenLastCalledWith({ behavior: "smooth", block: "end" });
    expect(scroll.mock.instances).toContain(container.querySelector(".sign-in-why-text"));
    await userEvent.click(screen.getByRole("button", { name: CLOSE_WHY }));

    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(/בטוחה ונוחה יותר/)).not.toBeInTheDocument();
    expect(container.querySelector(".sign-in")).not.toHaveClass("sign-in-open");
    expect(toggle).toHaveFocus();
  });
});
