# Data model

This document details the tables that [Architecture](architecture.md#storage) summarizes: each
table's keys, the attributes its items hold, its index and how long an item lives. Every table is
read and written through `src/common/store.py` and the modules beside it, so no other code builds
a key ([Data access behind one gateway](design-patterns.md#data-access-behind-one-gateway)).

Eight DynamoDB tables, billed per request. The user's Cognito `sub` leads every partition key, so
a user's items are one query and no table is scanned across users. The admin listing takes its
accounts from Cognito and then reads each user's own partition. The one query that crosses users
lists the shared chats through an index, below. The tables have no retention policy: deleting the
app stack deletes them with their data.

- **days** — pk `sub`, sk the calendar day (`YYYY-MM-DD`): `answers` (the closed day's answers to
  the questions), `questionnaire_version` (the version of `config/app.json` they answer) and
  `submitted_at`. A closed day is one item; an open day has none.
- **meals** — pk `sub`, sk `<day>#<meal id>`: `at`, `carbs_choice`, `vegetables`, `fruit`,
  `fat_servings`, `additions`, `portion` and `second_source`. The meal id starts with the time
  elapsed since the day's midnight (`HH:MM:SS`), so a day's meals sort by time, and ends with a
  random suffix that separates two meals reported in the same second. Older items are upcast as
  they are read
  ([Stored records are upcast as they are read](design-patterns.md#stored-records-are-upcast-as-they-are-read)).
- **water** — pk `sub`, sk `<day>#<entry id>`: `at` and `cc`, one amount of water recorded as it
  was drunk. The entry id is built as a meal id is, so a day's entries sort by time and two taps
  in the same second stay apart. An entry lives until its user deletes it.
- **nudge state** — pk `sub`, no sk: `state`, a map holding `muted` (reminders off) and `ses`
  (the address's SES verification status and when it was asked).
- **weights** — pk `sub`, sk the day of a measurement, or `target`, which sorts past every date:
  `kg` and, on a measurement, `at`. A date range never returns the target.
- **chat quota** — pk `<sub>#<day>`, no sk: `count`, the chat questions asked that day, and
  `expires_at`, the time-to-live attribute, so DynamoDB deletes a day's counter on its own and
  nothing resets it.
- **chat history** — pk `sub`, sk the answer's UTC timestamp: `question`, `answer`, `sources`
  (JSON), `app` when the app itself asked, `recommendation` on the user's one next-meal
  recommendation, and `visibility` on a shared chat. The index `ChatsByVisibility`, keyed by
  `visibility` and the same timestamp, lists every shared chat across users in one query; a
  private chat carries no `visibility` and never enters it. Chats are kept with no time limit.
- **undelivered** — pk `sub`, sk the UTC timestamp of the refusal: `subject` and `body` of a
  message SES refused to deliver. An item lives until its recipient dismisses it, so no message
  the recipient has not seen is dropped.
