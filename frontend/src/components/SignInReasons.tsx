/**
 * The toggle under the landing's sign-in button and the text it opens in place: why signing in
 * with Google is safe for a visitor who does not know this app, ending with a link to Google's own
 * account of it. The landing owns whether it is open, since the sign-in area frames itself while it
 * is. A close button at the end of the toggle's line closes it too, and the link marks that it
 * opens a new tab, so it is not taken for the way out. While it is closed, the end of the toggle's
 * line holds beside, what the landing places there.
 */
import { useEffect, useRef } from "react";
import type { ReactNode } from "react";

// Google's help page "How Sign in with Google helps you share data safely". It carries no
// language parameter, so Google answers in the visitor's own language.
const GOOGLE_HELP_URL = "https://support.google.com/accounts/answer/12921417";
const WHY = "למה להתחבר עם Google?";
const CLOSE = "סגירת ההסבר";
const LINK = "ההסבר המלא של Google";
// What a link that opens a new tab adds to its name, where the eye sees ↗.
const NEW_TAB = "(נפתח בכרטיסייה חדשה)";
// Each point is its bold lead and the text after it. The first two answer the fear of handing
// the app access to a Google account, since a worried reader discounts advantages until then; the
// last two argue the advantages.
const POINTS: [lead: string, rest: string][] = [
  [
    // The mark after the period keeps the lead's closing "Google." apart from the next "Google".
    `ההתחברות מאושרת על ידי Google.\u200F`,
    ` Google מוסרת לאפליקציה רק אימות לגבי הזהות שלכם, ללא גישה לנתונים שלכם`
      + " (מיילים, אנשי קשר ועוד).",
  ],
  ["השליטה אצלכם:", ` אפשר לנתק את האפליקציה בכל רגע, בהגדרות חשבון Google שלכם.`],
  [
    "אין עוד סיסמה לזכור,",
    ` ואין סיסמה שיכולה לדלוף מכאן: האפליקציה לא שומרת סיסמאות בכלל.`,
  ],
  [
    "ההגנות של Google עובדות בשבילכם:",
    " אימות דו-שלבי והתראה על כניסה חשודה שומרים גם על הכניסה לכאן.",
  ],
];

export function SignInReasons({ open, onOpenChange, beside }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  beside?: ReactNode;
}) {
  const toggle = useRef<HTMLButtonElement>(null);
  const text = useRef<HTMLDivElement>(null);
  // Opening scrolls down to the explanation's last line, which on a phone opens below the fold.
  useEffect(() => {
    if (open) text.current!.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [open]);
  return (
    <>
      <div className="sign-in-why-row">
        <button ref={toggle} type="button" className="sign-in-why" aria-expanded={open}
                onClick={() => onOpenChange(!open)}>
          {WHY}
        </button>
        {!open && beside}
        {open && (
          <button type="button" className="sign-in-why-close" aria-label={CLOSE}
                  onClick={() => {
                    onOpenChange(false);
                    // The close button leaves with the text, so focus returns to what reopens it.
                    toggle.current?.focus();
                  }}>
            ✕
          </button>
        )}
      </div>
      {open && (
        <div ref={text} className="sign-in-why-text">
          <p>כניסה עם Google <strong>בטוחה ונוחה יותר</strong> מפתיחת חשבון עם סיסמה חדשה.</p>
          <ul className="landing-details">
            {POINTS.map(([lead, rest]) => (
              <li key={lead}><strong>{lead}</strong>{rest}</li>
            ))}
          </ul>
          <a href={GOOGLE_HELP_URL} target="_blank" rel="noreferrer"
             aria-label={`${LINK} ${NEW_TAB}`}>
            {LINK} <span aria-hidden="true">↗</span>
          </a>
        </div>
      )}
    </>
  );
}
