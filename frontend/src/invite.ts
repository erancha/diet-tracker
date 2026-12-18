// The WhatsApp invite — the single source for the account menu's item and the landing page's
// link, so the pitch cannot drift between the two.

// The invite's paragraphs after its opening one: what the app does and what it asks of no one.
const PITCH_PARAGRAPHS = [
  "🥗 רושמים כל ארוחה כשאוכלים אותה, והאפליקציה נותנת ציון יומי, גרפים ומעקב משקל מול היעד.",
  "🤖 יש בה עוזר AI שעונה על כל שאלה על התוכנית ישר מתוך המסמכים שלה, ותזכורות במייל ששומרות" +
    " עליך בתלם.",
];

// Closes the last pitch paragraph and leads into the app's address on the line under it.
const FREE_CALL = "🎁 השימוש בחינם:";
// The line leading into the demo's address, which needs no sign-in.
const DEMO_CALL = "▶️ יש גם הדגמה קצרה, בלי להירשם:";
// The animated walkthrough, published beside the app.
const DEMO_PATH = "/demo.html";

// The wa.me composer with the invite prefilled, leaving only the pick of a contact or group.
// The admin invites as the app's developer; everyone else passes on a recommendation. An empty
// line separates the paragraphs. The app's address sits right under the line that says it is
// free, and the demo's under the line that announces it, so WhatsApp renders each as a tappable
// link and a reader who wants the demo taps straight into it. Both come from the page's own
// origin, so they name whichever environment sent the invite.
export function whatsAppInviteUrl(developedBySender: boolean): string {
  const { origin } = window.location;
  const opening = developedBySender ? "פיתחתי" : "קיבלתי המלצה על";
  const paragraphs = [
    `היי! 👋 ${opening} אפליקציה חינמית למעקב תזונה: במקום לספור קלוריות, שומרים על 4 הרגלים` +
      " פשוטים ובריאים.",
    ...PITCH_PARAGRAPHS.slice(0, -1),
    `${PITCH_PARAGRAPHS.at(-1)} ${FREE_CALL}\n${origin}`,
    `${DEMO_CALL}\n${origin}${DEMO_PATH}`,
  ];
  const message = paragraphs.join("\n\n");
  return `https://wa.me/?text=${encodeURIComponent(message)}`;
}
