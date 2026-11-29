# API endpoints

This document details every route behind the entry points that
[Architecture](architecture.md#the-entry-points) summarizes: who may call it, what it takes and
answers, and its limits. The browser reaches the app through one HTTP API, whose routes two
functions serve, the api function and the chat function. The rules the routes enforce are in
[Domain rules](domain-rules.md); the functions no request waits on are in
[Workers' responsibilities and flows](workers.md).

The HTTP API's Cognito authorizer checks the caller's token on every route, none excepted. Each
handler takes the caller from the token's `sub` and `email` claims, so no body or path names a
user. A malformed field is a 400 naming it, and a write naming a day record, meal, weight, chat or
message the caller does not hold is a 404.

## The api function

The api function (`src/handlers/api.py`) has a 30-second time limit:

- **Days** — `POST /days` closes a day with its `answers` (`date` optional, today by default); it
  is a 400 outside the [small-hours grace window](domain-rules.md#day-lifecycle) or below the
  floors the day's meals and recorded water set. `GET /days` returns the last 30 days' records
  with their excluded points, today's and yesterday's meals with their derived values and
  recorded water, and what the header
  shows: `muted`, the undelivered messages, and `email_verified`, whether SES delivers to the
  caller's address (asked of SES again at most once a minute). `GET /days/{date}` returns any
  stored day's meals, derived values and recorded water, read-only. `DELETE /days/{date}`
  removes a record; it is a 400 outside the grace window, which for a deletion shuts at the
  earlier `day_close.delete_until`.
- **Meals** — `POST /meals` records one meal; its day comes from its timestamp, which carries a
  UTC offset. `PUT /meals/{date}/{id}` and `DELETE /meals/{date}/{id}` replace or remove one, the
  replacement free to change the time within the same day. Each is a 400 outside the grace window
  or for a field the [scoring rules](domain-rules.md#meal-log-and-scoring) do not allow, a 409 on
  a closed day or, for a new meal, on a day already holding `meals.max_per_day`, and answers the
  day's meals and derived values.
- **Water** — `POST /water` records one amount of water, `cc`, drunk now (`date` optional, today
  by default); `DELETE /water/{date}/{id}` removes one recorded amount. Each is a 400 outside the
  grace window, as is a `cc` that is not one of `water.amounts_cc`; a 409 on a closed day; a
  deletion is a 404 for an entry the day does not hold. Each answers the day as the meal routes
  do, with `water`: the day's `entries`, their `total_cc` and the `floor` the total sets under
  the close's water answer ([Day lifecycle](domain-rules.md#day-lifecycle)).
- **Weight** — `GET /weight` returns the target (null when unset) and every measurement in date
  order. `PUT /weight` records today's `kg`, stamped with the clock's time, and
  `PUT /weight/target` sets the target; both are a 400 outside `weight.limits`.
  `DELETE /weight/{date}` removes one measurement, at any date. Each answers the whole weight view.
- **Notifications** — `PUT /notifications` sets `muted`, the account's opt-out from every
  notification, and answers the stored value.
- **Undelivered** — `DELETE /undelivered/{at}` dismisses one message SES refused, named by the
  time of the refusal.
- **Admin** — `GET /admin/activity` lists every user's counts
  ([User activity](features.md#user-activity-admin)); it is a 403 for any address other than the
  stack's `AdminEmail`.

## The chat function

The chat function (`src/handlers/chat.py`) has a 60-second time limit, for the reason
[The entry points](architecture.md#the-entry-points) gives. Four of its routes reach the answering
service. Asking, recommending and summarizing each spend one question of the caller's
[daily cap](features.md#knowledge-base-chat) first and are a 429 past it; the cap is the stack's
`ChatDailyLimit` (5, set in `scripts/lib/stack-params.sh`) unless `ChatDailyLimitOverrides` names
the caller's address. A source link spends none. On a deployment with no answering service all
four are a 503 that spends nothing, and an unreachable or hung service is a 502.

- **Asking** — `POST /chat` asks `question`; with `at` it is a follow-up replacing that chat under
  a new timestamp, and with `app` the chat is marked as app-written.
  `POST /chat/recommendation` asks for the next meal and replaces the caller's one recommendation
  chat; it is a 400 on a closed day, before spending. `POST /chat/{at}/summary` replaces a chat
  with a digest of it. Each answers the stored chat.
- **Transcript** — `GET /chat` returns the caller's chats, newest first, and `DELETE /chat/{at}`
  removes one. `GET /chat/count` sizes both lists without reading them: the caller's chats, how
  many the app wrote, how many the caller shared, and how many others shared.
  `GET /chat/existing` with `?question=` returns the caller's newest chat opened with that
  question and the newest one another user shared under it, each null when there is none.
- **Sharing** — `PUT /chat/{at}/visibility` with `{"visibility": "public"}` opens a chat to every
  signed-in user, and `DELETE /chat/{at}/visibility` makes it private again. `GET /chat/public`
  lists other users' shared chats, newest first, each under its asker's address.
- **Sources** — `POST /chat/source-url` returns a short-lived link to a cited document named by
  `fileName`, without spending quota; it is a 404 when the service holds no such document.
