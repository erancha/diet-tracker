import { describe, expect, it } from "vitest";
import { whatsAppInviteUrl } from "./invite";

const decodedText = (url: string) => {
  expect(url.startsWith("https://wa.me/?text=")).toBe(true);
  return decodeURIComponent(url.slice("https://wa.me/?text=".length));
};

describe("whatsAppInviteUrl", () => {
  it("opens with the sender as the app's developer for the admin account", () => {
    const text = decodedText(whatsAppInviteUrl(true));

    expect(text).toContain("פיתחתי");
    expect(text).not.toContain("קיבלתי המלצה");
  });

  it("opens with a received recommendation for everyone else", () => {
    const text = decodedText(whatsAppInviteUrl(false));

    expect(text).toContain("קיבלתי המלצה");
    expect(text).not.toContain("פיתחתי");
  });

  it("pitches the free app, the habits-over-calories focus and the AI assistant", () => {
    const text = decodedText(whatsAppInviteUrl(false));

    expect(text).toContain("חינמית");
    expect(text).toContain("קלוריות");
    expect(text).toContain("הרגלים");
    expect(text).toContain("AI");
  });

  it("gives the app's address, then the demo's, each right under the line that leads into it", () => {
    const text = decodedText(whatsAppInviteUrl(false));

    const paragraphs = text.split("\n\n");
    expect(paragraphs.length).toBeGreaterThan(2);
    for (const paragraph of paragraphs.slice(0, -2)) expect(paragraph).not.toContain("\n");
    const [signUp, demo] = paragraphs.slice(-2).map((paragraph) => paragraph.split("\n"));
    expect(signUp).toHaveLength(2);
    expect(signUp[0]).toMatch(/^🤖 .* 🎁 השימוש בחינם:$/);
    expect(signUp[1]).toBe(window.location.origin);
    expect(demo).toEqual([
      "▶️ יש גם הדגמה קצרה, בלי להירשם:", `${window.location.origin}/demo.html`,
    ]);
  });
});
