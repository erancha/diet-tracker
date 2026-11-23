// The WhatsApp invite — the single source for the account menu's item and the landing page's
// link, so the pitch cannot drift between the two.

// The invite's paragraphs after its opening one: what the app does and what it asks of no one.
const PITCH_PARAGRAPHS = [
  "🥗 רושמים כל ארוחה כשאוכלים אותה, והאפליקציה נותנת ציון יומי, גרפים ומעקב משקל מול היעד.",
  "🤖 יש בה עוזר AI שעונה על כל שאלה על התוכנית ישר מתוך המסמכים שלה, ותזכורות במייל ששומרות" +
    " עליך בתלם.",
];

// The call to action, leading into the app's address on the line under it.
const SIGN_UP_CALL = "🎁 נרשמים בחינם עם חשבון Google, ויש שם גם ▶️ הדגמה:";

// The wa.me composer with the invite prefilled, leaving only the pick of a contact or group.
// The admin invites as the app's developer; everyone else passes on a recommendation. An empty
// line separates the paragraphs. The app's address closes the message right under the call to
// action, so WhatsApp renders it as a tappable link with a preview, and coming from the page's
// own origin, it names whichever environment sent it.
export function whatsAppInviteUrl(developedBySender: boolean): string {
  const opening = developedBySender ? "פיתחתי" : "קיבלתי המלצה על";
  const paragraphs = [
    `היי! 👋 ${opening} אפליקציה חינמית למעקב תזונה: במקום לספור קלוריות, שומרים על 4 הרגלים` +
      " פשוטים ובריאים.",
    ...PITCH_PARAGRAPHS,
    SIGN_UP_CALL,
  ];
  const message = `${paragraphs.join("\n\n")}\n${window.location.origin}`;
  return `https://wa.me/?text=${encodeURIComponent(message)}`;
}
