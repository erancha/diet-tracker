// Domain types shared across the frontend: config/app.json as the frontend fetches it, and the
// API's payloads — history, meals, weight, chat, undelivered mail and the admin overview.

export interface Choice {
  id: string;
  // What the choice is called, on its own. The carbs grades read as a name and a list of what the
  // grade covers, and the two are held apart so a label can be shown at either density.
  label: string;
  // What the grade covers, listed. Present only on the carbs choices; every other question's
  // choices name themselves completely.
  examples?: string;
  value: number;
  // A choice phrased as an open-ended bound ("מעל 12 שעות") answers for everything past the
  // ladder's last measured step: its value is a sentinel one step beyond, not a quantity, so
  // only its wording states its meaning and it marks no gridline position.
  bound?: boolean;
  // Present only on an addition the program allows in a daily quantity: how many routine
  // servings of it a day may carry before its surcharge starts.
  daily_allowance?: number;
}

export interface Question {
  id: string;
  type: "single" | "points";
  text: string;
  choices: Choice[];
  // Trend-panel heading; a question carrying either field charts as a panel. panel_title is a
  // full standalone heading, panel_qualifier a suffix to text — composed by panelTitle, which
  // documents when each applies.
  panel_title?: string;
  panel_qualifier?: string;
  // Present only on a question whose day value sums a count each meal records: the most one
  // meal may record.
  per_meal_max?: number;
  max?: number;
  // Present only on points questions: what one meal must cost — its grade, second source,
  // extra fruit and additions together — to count as heavy. The day-scope counterpart is this
  // question's rule threshold, so each scope states its bound once, priced the same way.
  heavy_meal?: number;
  // Present only on the carbs question: the points each fruit after the day's first adds to its
  // meal. Every grade includes one fruit, so only the day's first rides free.
  extra_fruit?: number;
  // Present only on the carbs question: the accompaniments a meal may carry (a sweet, alcohol),
  // each with the point cost a routine amount of it adds on top of the meal's grade. Not
  // choices, so they never appear in the grade picker.
  additions?: Choice[];
  // Present only on the carbs question: the scale an addition's amount is recorded on, reaching
  // past 100% — the surcharge prices a routine amount, so a taste costs less and a heaped one
  // more. `default` names the step a newly checked addition carries.
  amounts?: { default: string; options: ScaleOption[] };
  // Present only on the carbs question: the quantity axis the grade ladder does not carry — the
  // helping-size scale shared by both of a plate's carb sources. The primary source offers a
  // helping only from `from_value` up, where a lighter helping is a distinction worth drawing, or
  // from the helping's own lower `from_value`. `default` names the step either picker opens on.
  portions?: { from_value: number; default: string; options: ScaleOption[] };
  // Present only on the carbs question: the second-carb-source contract. A plate earns a second
  // source only around a primary grade weighing in (0, primary_grade_max]. A second source that is
  // itself light — up to light_grade_max — merges into the plate, the higher grade speaking for
  // both; a heavier one always carries one of the shared helpings, adding its grade at that
  // percentage.
  second_source?: { primary_grade_max: number; light_grade_max: number };
  // Present only on the carbs question: what the program excludes from its six non-treat days —
  // every carb source graded excluded_grade or heavier, and the additions excluded_additions
  // names. The trend chart plots the part of each day score they account for beside the score.
  excluded_grade?: number;
  excluded_additions?: string[];
  // Display floor: history answers below it redden as a shortfall, day by day, without the
  // background a rule crossing earns. It is a mark of the history table alone; no other surface
  // reads it.
  warn_below?: number;
  // The day value the plan treats as routine: a history cell holding any other value is bolded,
  // so deviations to either side stand out down the column while routine days recede.
  norm?: number;
  // What the question measures. Named once in the day-scope heading, so the values under it are
  // free to read as bare numbers instead of repeating it per row.
  unit?: string;
  // Hover explanation shown wherever the question text is a heading.
  tooltip?: string;
  // Day-scope heading (see questionTitle). day_title is a full standalone heading, for a day
  // value that is not the question's subject — the carbs question's day value is the whole
  // day's score, additions included, so a heading built on the carbs text would misname it.
  // day_qualifier is a suffix to text, as meal_qualifier is for a tracker meal's single grade.
  day_title?: string;
  day_qualifier?: string;
  meal_qualifier?: string;
}

export interface Rule {
  id: string;
  question_id: string;
  at_least?: number;
  above?: number;
  below?: number;
}

export interface Questionnaire {
  version: number;
  questions: Question[];
  rules: Rule[];
}

// Months the weight chart may span. null is the whole series; the values mirror CHART_SPANS in
// src/common/appconfig.py, which rejects a configured span the selector cannot offer.
export type ChartSpan = 1 | 3 | 12 | null;

export interface WeightSettings {
  // The span the chart opens on.
  chart_months: ChartSpan;
  // Kilogram bounds the weight inputs constrain to, matching what the API accepts.
  limits: { min_kg: number; max_kg: number };
}

// One sample-question link above the chat composer: the short link text, and the full question
// it pastes into the input.
export interface ChatSampleQuestion {
  label: string;
  question: string;
}

// Frontend-only section of config/app.json — load() in src/common/appconfig.py picks out only
// the keys it names, so this rides along without touching the Lambdas.
export interface ChatSettings {
  // How often the chat reads the transcript for an answer the API's gateway gave up waiting for.
  answer_poll_seconds: number;
  sample_questions: ChatSampleQuestion[];
}

// Frontend-only section, like ChatSettings.
export interface NextMealSettings {
  // How long before the next meal is due (nextMealDue in dates.ts) the tracker's recommendation
  // button reads as timely rather than greyed.
  suggest_before_hours: number;
  // A recommendation younger than this is shown again on the next press instead of asked anew.
  reuse_within_hours: number;
}

export interface MealsSettings {
  // Meals a day may hold. The tracker folds recording away at this count, matching the cap the
  // API enforces.
  max_per_day: number;
}

export interface WaterSettings {
  // The amounts, in cc, the tracker's water control offers, in display order; the API accepts
  // exactly these.
  amounts_cc: number[];
  target: WaterTarget;
}

// The day's water target. The amount a day should hold by a given minute grows evenly from
// nothing at start to cc at end, both zero-padded "HH:MM" wall-clock times; the water control
// measures the day's recorded total against it.
export interface WaterTarget {
  cc: number;
  start: string;
  end: string;
}

// Small-hours grace bounds for the previous day, zero-padded "HH:MM" wall-clock times mirroring
// DayCloseConfig in src/common/appconfig.py: until close_until the tracker still targets an
// unclosed yesterday, and until delete_until (never later than close_until) its record may still
// be deleted from the history table.
export interface DayCloseSettings {
  close_until: string;
  delete_until: string;
  // Eating-window hours a day's meals must span before the tracker offers closing.
  min_window_hours: number;
  // Evening "HH:MM" from which the tracker offers closing a day holding any meal, whatever its
  // eating window.
  close_from: string;
  // Evening "HH:MM", no earlier than close_from, from which the tracker draws the eye to closing.
  highlight_from: string;
}

// The weekday the program's week turns on, as one of the EventBridge Scheduler tokens
// WEEKDAY_TOKENS in dates.ts mirrors: the treat meal is aimed at it and the weigh-in falls on it.
// The trend chart frames that column and the weight section opens on it; no rule scores by it,
// and no stored day is marked by it — the frame is a target drawn on a chart, not something the
// app records.
export interface TreatDaySettings {
  weekday: string;
}

// config/app.json as the frontend fetches it from its own origin.
export interface AppConfigFile {
  questionnaire: Questionnaire;
  weight: WeightSettings;
  meals: MealsSettings;
  water: WaterSettings;
  next_meal: NextMealSettings;
  day_close: DayCloseSettings;
  treat_day: TreatDaySettings;
  chat: ChatSettings;
}

// A single question's stored answer — always a number (points, counts, hours, liters).
export type AnswerValue = number;

/** One step of a quantity scale — a carb source's helping, an addition's amount — pricing what
 * it is recorded on at `percent` of its value. */
export interface ScaleOption {
  id: string;
  label: string;
  percent: number;
  // Present only on a helping offered below its scale's own threshold: the lowest grade weight it
  // is offered for. Mirrors from_value on ScaleOption in src/common/questionnaire.py.
  from_value?: number;
}

/** A plate's second carb source: the grade it drew on and the helping it was eaten as. A light
 * grade merges into the plate and carries no portion (null); a heavier grade always carries one
 * of the configured portion ids. */
export interface CarbSource {
  carbs_choice: string;
  portion: string | null;
}

/** One addition on a plate: which accompaniment, and how much of it — an amount id from the
 * carbs question's amounts scale, or null on a meal recorded before the scale existed, which
 * prices as the whole surcharge. */
export interface MealAddition {
  id: string;
  amount: string | null;
}

export interface Meal {
  id: string;
  at: string;
  carbs_choice: string;
  vegetables: boolean;
  fruit: boolean;
  // Concentrated-fat servings the meal carried, by the program's serving definitions; the day
  // sums them.
  fat_servings: number;
  // The meal's additions, each with its amount; the server normalizes legacy sweet-flag and
  // bare-id records into this shape.
  additions: MealAddition[];
  // The helping the meal's own grade was eaten as — one of the configured portion ids, or null
  // when no helping is recorded: a grade below the scale's threshold, or a meal the server read
  // from before the scale existed.
  portion: string | null;
  // A second carb source on the same plate. A light one merges into the plate, the higher grade
  // speaking for both; a heavier one — a slice of white bread beside a grade 2 bowl — rides at
  // its recorded helping priced beside the plate's grade. Null on a plate that drew on one source.
  second_source: CarbSource | null;
}

export type Derived = {
  carbs: number;
  meals: number;
  vegetables: number;
  eating_window: number;
  fat: number;
}

// One amount of water recorded as it was drunk.
export interface WaterEntry {
  id: string;
  at: string;
  cc: number;
}

// A day's recorded water: its entries oldest first, what they sum to, and the value of the water
// answer the total reaches, below which the close offers no answer.
export interface DayWater {
  entries: WaterEntry[];
  total_cc: number;
  floor: number;
}

export interface DayPayload {
  date: string;
  meals: Meal[];
  derived: Derived;
  water: DayWater;
}

export interface Day {
  date: string;
  answers: Record<string, AnswerValue>;
  // The part of the day's carb score that came from what the program excludes on its six
  // non-treat days, derived from the day's recorded meals. Never above the carb answer itself,
  // since every point it counts is also counted there.
  excluded: number;
}

// One message the app addressed to the user that SES refused to deliver, kept so the header can
// show what never reached their inbox. The body is the text as the sending job wrote it, without
// the mute footnote and app link an email closes with.
export interface UndeliveredMessage {
  // UTC ISO timestamp of the refusal — the message's identity for a dismissal.
  at: string;
  subject: string;
  body: string;
  // The right-to-left HTML the email carried, rendered by the server from the same body. Shown
  // as the message itself, so the bell presents the mail that never arrived rather than a
  // re-typeset copy of it.
  html: string;
}

export interface HistoryResponse {
  // Sorted newest first, so days[0] is the most recent recorded day.
  days: Day[];
  today: DayPayload;
  yesterday: DayPayload;
  // Whether the account has opted out of the reminders and recaps it would otherwise be sent.
  // The app itself is unaffected — a muted account still sees its own red marks here.
  muted: boolean;
  // Newest first. Rides along with muted because both feed the header alone.
  undelivered: UndeliveredMessage[];
  // Whether the sending account may deliver mail to the address: false until the user confirms
  // the verification request sign-up sent them. Read by the welcome panel's mail step and by the
  // header's hint under an undelivered message, both of which stand while the address is
  // undeliverable, however much the account has recorded.
  email_verified: boolean;
}

// The history payload carrying how long its own request took. The number is measured in the
// browser by api.ts, not sent by the server: it covers the network, token verification, Lambda
// start and the reads together — the whole wait the trend chart sits behind.
export interface LoadedHistory extends HistoryResponse {
  loadedInMs: number;
}

export interface NotificationSettings {
  muted: boolean;
}

// A count split into the trailing week and the account's whole history.
export interface WeekAndTotal {
  week: number;
  total: number;
}

// One pool account in the admin's activity overview: week-and-total counts, an all-time weighing
// count and a target-set flag only, no recorded content — the target arrives as a boolean, never
// as the kilograms. The server returns the list ordered by the trailing week, most active first.
export interface AdminActivityUser {
  email: string;
  days: WeekAndTotal;
  meals: WeekAndTotal;
  chats: WeekAndTotal;
  weights: number;
  target: boolean;
}

export interface AdminActivity {
  users: AdminActivityUser[];
}

export interface NewMeal {
  at: string;
  carbs_choice: string;
  vegetables: boolean;
  fruit: boolean;
  fat_servings: number;
  additions: MealAddition[];
  portion: string | null;
  second_source: CarbSource | null;
}

export interface SubmitResult {
  date: string;
}

export interface WeightEntry {
  date: string;
  kg: number;
  // Wall-clock "HH:MM" the weighing was recorded at. Null on weighings recorded before the time
  // was kept; a reading that needs the time leaves those weighings out.
  at: string | null;
}

export interface WeightPayload {
  // null until the user sets a target — the chart then draws no reference line.
  target: number | null;
  // Oldest first, the order the chart plots them in.
  entries: WeightEntry[];
}

export interface ChatSource {
  fileName: string;
  // Best similarity score among the document's retrieved chunks, 0–1.
  score: number;
}

export interface ChatAnswer {
  answer: string;
  // Empty when no document matched the question.
  sources: ChatSource[];
  // UTC ISO timestamp keying the stored chat — its identity for a later delete. A follow-up's
  // answer carries a fresh key.
  at: string;
}

// The answer to a next-meal recommendation, with the question the app composed on the user's
// behalf, since the client never saw it.
export interface NextMealRecommendation extends ChatAnswer {
  question: string;
}

// The visibilities a chat can be shared under: "public" is readable by every signed-in user.
export type ChatVisibility = "public";

// One stored exchange from the user's chat history: a question and its answer, or — once
// summarized — a conversation's opening question and the digest standing for the whole of it.
export interface ChatTurn {
  question: string;
  answer: string;
  sources: ChatSource[];
  // Whether the answer is a digest rather than a reply to the question. It stands until the chat
  // moves on: a follow-up replaces the digest and clears the mark.
  summarized: boolean;
  // Whether the app composed the question — a weekly recap, or one of the guided questions a
  // panel puts to the chat — rather than the user typing it. It follows the chat through
  // follow-ups and digests.
  app: boolean;
  // Whether this is the user's one next-meal recommendation chat, which each press of the
  // tracker's button replaces. Follows the chat through follow-ups, like the app mark.
  recommendation: boolean;
  // Who besides the asker may read the chat; null while the asker has not shared it. Follows
  // the chat through follow-ups and digests, like the app mark.
  visibility: ChatVisibility | null;
  // UTC ISO timestamp of the chat's latest answer — the transcript's sort key.
  at: string;
}

export interface ChatTranscript {
  // Newest first, the order the chat renders them in.
  turns: ChatTurn[];
}

// One chat another user shared with everyone, under its asker's address.
export interface PublicChat extends Omit<ChatTurn, "visibility"> {
  email: string;
}

export interface PublicChats {
  // Newest first, across every user but the reader.
  chats: PublicChat[];
}

// What the chat's toggles show before either list is loaded: the reader's transcript size, how
// many of it the app wrote, how many of it the reader shared, and how many chats other users
// shared.
export interface ChatCount {
  own_total: number;
  own_app: number;
  own_shared: number;
  public_total: number;
}

// The chats already opened with a question, looked up before it is sent: the reader's own newest
// one, and the newest another user shared, each null when there is none.
export interface ExistingChat {
  own: { at: string } | null;
  shared: { at: string; email: string } | null;
}
