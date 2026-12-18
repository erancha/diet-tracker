/**
 * The signed-out screen, laid out like every Google sign-in landing page of this author's apps
 * (the shared styles/landing.css): one card holding the tab's icon, the app name, a tagline and
 * the running build, a one-line pitch and three numbered steps, a "יותר" toggle that adds the
 * details, and the sign-in button with its explanation, whose line ends on the demo link so a
 * phone's first screen shows it; under the card, links to a WhatsApp invite and the source. The
 * details carry the chat and the four שכפ"צ habits with their daily targets.
 */
import { useState } from "react";
import type { ReactNode } from "react";
import { APP_TITLE } from "../appTitle";
import { whatsAppInviteUrl } from "../invite";
import { isFirstLandingVisit } from "./landingVisit";
import { SignInReasons } from "./SignInReasons";

// The carb-grade ladder, published beside the app from frontend/public.
const CARB_GRADES_PATH = "carb-grades.html";
// The animated walkthrough, published beside the app from the same directory.
const DEMO_PATH = "demo.html";
const DEMO_HINT = "ניתן להאט את ההדגמה; מומלץ לראות במסך מחשב";
const SOURCE_URL = "https://github.com/erancha/diet-tracker";
const DEMO_MARK = "▶️";
const INVITE_MARK = "💬";

const STEPS: { title: string; text: string }[] = [
  {
    title: "רושמים כל ארוחה כשאוכלים אותה",
    text: "מקור הפחמימות והכמות, ירקות ותוספות. לא סופרים קלוריות.",
  },
  {
    title: "סוגרים את היום",
    text: "שלושה מההרגלים נקראים מהרישום עצמו, ולכן בסוף היום מוסיפים רק כמה מים שתיתם.",
  },
  {
    title: "רואים את ההתקדמות",
    text: "ציון יומי (נמוך = טוב), גרף של עשרת הימים האחרונים ומעקב משקל שבועי מול היעד.",
  },
];

/** An emoji before a link's words, kept out of the link's accessible name and its underline. */
function LinkMark({ mark }: { mark: string }) {
  return <span className="link-mark" aria-hidden="true">{mark}</span>;
}

export function Landing({ onSignIn, chatAvailable }: {
  onSignIn: () => void;
  // Whether this deployment configures the service answering the in-app chat. The landing page
  // advertises the app, so it names the chat only where there is one.
  chatAvailable: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  // Opening the sign-in explanation folds the details back, so one subject is open at a time.
  const foldOnExplain = (event: { target: EventTarget }) => {
    const toggle = (event.target as Element).closest(".sign-in-why");
    if (toggle?.getAttribute("aria-expanded") === "false") setExpanded(false);
  };
  const [explained, setExplained] = useState(false);
  // One line above the steps, so the card stays short enough for a phone's first screen to reach
  // the demo link at the end of the sign-in question's line.
  const pitch = (
    <>
      <strong>ארבעה הרגלים פשוטים, שכפ"צ:</strong> <strong>ש</strong>תיה, <strong>כ</strong>מות
      ירקות, <strong>פ</strong>תיחת חלון אכילה ו<strong>צ</strong>מצום ארוחות. האפליקציה עוזרת
      לשמור עליהם יום אחרי יום, <strong>עם תזכורת במייל</strong> כשיום לא נסגר ולשקילה השבועית.
    </>
  );
  const details: ReactNode[] = [
    ...(chatAvailable
      ? [
        <>
          <strong>עוזר AI בתוך האפליקציה</strong> עונה על שאלות על התוכנית ישירות ממסמכי המקור
          שלה, וממליץ מה לאכול בארוחה הבאה.
        </>,
      ]
      : []),
    <>
      היעדים היומיים: <strong>ש</strong>תיית מים, 2.5 ליטר ומעלה; <strong>כ</strong>מות ירקות,
      בשתי ארוחות לפחות; <strong>פ</strong>תיחת חלון אכילה, עד 12 שעות מהארוחה הראשונה ועד
      האחרונה; <strong>צ</strong>מצום ארוחות, 2-3 ארוחות בלי נשנושים ביניהן.
    </>,
    <>
      הציון היומי הוא סכום הנקודות של הארוחות, לפי דרגת ה
      <a href={CARB_GRADES_PATH} target="_blank" rel="noreferrer">פחמימות / קמחים / סוכרים</a>
      {" "}של כל ארוחה והתוספות שלה.
    </>,
    <>אפשר להשלים את יום אתמול גם אחרי חצות.</>,
    <>
      התזכורות מגיעות במייל (כדאי לוודא שהן לא נוחתות בספאם), ואם רוצים גם בטלגרם: תזכורת כשיום
      חסר, תזכורת שקילה שבועית וסיכום שבועי.
    </>,
    ...(chatAvailable
      ? [<>אפשר לשתף צ'אט עם כל המשתמשים, ולקרוא צ'אטים שאחרים שיתפו עם כולם.</>]
      : []),
  ];
  return (
    <main className={isFirstLandingVisit() ? "landing landing-first-visit" : "landing"}>
      <div className="landing-card" onClick={foldOnExplain}>
        <h1 className="app-heading">
          {/* The same file as the tab's icon, so the two cannot drift apart; decorative. */}
          <img className="app-icon" src="favicon.svg" alt="" /> {APP_TITLE}
        </h1>
        {/* Siblings of the heading, so the heading's accessible name stays the bare title. */}
        <p className="app-tagline landing-flash">יומן ארוחות בלי ספירת קלוריות</p>
        <p className="app-version">גירסה {__APP_VERSION__}, {__APP_COMMIT_DATE__}</p>
        <p className="landing-pitch">{pitch}</p>
        <ol className="landing-steps">
          {STEPS.map((step) => (
            <li key={step.title}>
              <span><strong>{step.title}</strong>: {step.text}</span>
            </li>
          ))}
        </ol>
        {expanded && (
          <ul className="landing-details">
            {details.map((detail, i) => <li key={i}>{detail}</li>)}
          </ul>
        )}
        <button type="button" className="landing-more" aria-expanded={expanded}
                onClick={() => setExpanded(!expanded)}>
          {expanded ? "פחות" : "יותר"}
        </button>
        {/* While the explanation of signing in with Google is open, the sign-in area is framed as
            one panel, so the text about Google reads apart from the pitch above it. */}
        <div className={explained ? "sign-in sign-in-open" : "sign-in"}>
          <button type="button" className="sign-in-button" onClick={onSignIn}>
            <span className="sign-in-mark" aria-hidden="true">G</span>
            התחברות עם Google
          </button>
          <SignInReasons open={explained} onOpenChange={setExplained} beside={
            // The demo is this site's own page: its tab keeps the tie to this one.
            <a href={DEMO_PATH} className="demo-link landing-flash" target="_blank" rel="opener"
               title={DEMO_HINT}>
              <LinkMark mark={DEMO_MARK} />
              הדגמה
            </a>
          } />
        </div>
      </div>
      <footer className="landing-links">
        {/* A visitor is not the developer, so the invite speaks as a received recommendation. */}
        <a href={whatsAppInviteUrl(false)} target="_blank" rel="noreferrer">
          <LinkMark mark={INVITE_MARK} />
          הזמנת חברים ב-WhatsApp
        </a>
        <a href={SOURCE_URL} target="_blank" rel="noreferrer">קוד המקור ב-GitHub</a>
      </footer>
    </main>
  );
}
