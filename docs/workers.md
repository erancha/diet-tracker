# Workers' responsibilities and flows

The workers are the nudge function and the app-question function; this document details the
triggers, steps, limits and retries of each, behind the entry points that
[Architecture](architecture.md#the-entry-points) summarizes. A worker is a function no request
waits on: EventBridge Scheduler wakes the first, and an SQS queue feeds the second. When each job
is due and what it decides and says — which week a recap reads, when a day earns a debrief — is
in [Nudges](domain-rules.md#nudges). The routes a request does wait on are in
[API endpoints](api.md).

## The nudge function

`NudgeFunction` (`handlers/nudge.handler` in `src/handlers/nudge.py`) is invoked by six
EventBridge Scheduler schedules, each with no flexible window and each naming its job as
`{"job": ...}`. [Nudges](domain-rules.md#nudges) gives the time each job is due at:

- `EarlyCallSchedule`, `LastCallSchedule` and `AfterMidnightCallSchedule` each name `last_call`,
  one schedule per call of the night.
- `AutoCloseSchedule` names `auto_close`, daily at the minute and hour the stack's
  `CloseUntilCron` parameter holds (`0 2` by default, which is 02:00).
- `WeeklySchedule` names `weekly`, on the weekday the stack's `TreatDayWeekday` parameter holds
  (`FRI` by default).
- `MorningSchedule` names `morning_notifications`, daily at the hour the stack's `MorningHour`
  parameter holds (8 by default).

The three parameters carry values `config/app.json` declares
([Versioned configuration](domain-rules.md#versioned-configuration)).

Each run of a job that messages users lists the user pool, drops the accounts that opted out,
and loops over everyone left in one invocation, sending per user. The automatic close messages
no one, so it loops over the whole pool: for each user it reads the three newest days whose
close window has shut, and for each that holds meals and no record it reads the recorded water
and writes the day's record ([Day lifecycle](domain-rules.md#day-lifecycle)). Reading three
days back closes, a night late, a day whose own night the schedule did not run on: EventBridge
Scheduler skips the one night a year on which 02:00 does not exist in Asia/Jerusalem, when the
clocks move forward. A user whose close fails is logged and passed over, and the run fails
after the last user, so one bad record costs no one else their close. The last call and the
weigh-in reminder are sent from inside the loop of their job. The jobs that ask the answering
service — the weekly recap for every user, the morning debrief for whoever earned one — only
queue, one message per user naming the job, the user's
`sub` and email, and the day the job ran on (yesterday, for a debrief). A deployment configuring
no answering service queues no debrief. The function's time limit is 300 seconds, since its run
time scales with the pool rather than with one request. The template sets no retry policy on the
schedules.

## The app-question function

`AppQuestionFunction` (`handlers/nudge.queued_handler`, in the same module) consumes
`AppQuestionQueue`, one message per invocation, so a slow answer for one user delays no one else
and a crash takes one user with it. The day rides in the message, so every user is measured from
the same day however late their message is answered.

- **Recap** — it reads the user's week and the one before it, stores the findings as a chat of
  the user's, asks the answering service for its reading as a follow-up on that chat, and emails
  the result. A week whose chat the transcript already holds is followed up on that chat rather
  than stored again. A week with no closed day is mailed as it is, neither stored nor asked
  about.
- **Debrief** — it looks for the day's debrief in the transcript and stops when one is stored;
  otherwise it asks the answering service the debrief's question, stores the exchange as a chat
  the app wrote, and emails it.

Its limits:

- **Time limit** — 90 seconds: the answering service's wait (`APP_QUESTION_TIMEOUT_SECONDS`, 55
  seconds) plus the reads and the send around it.
- **Concurrency** — two invocations at most (`MaximumConcurrency`, the lowest SQS allows): the
  answering service's API key admits one request a second with a burst of five, and each reading
  holds its request for seconds.
- **Visibility timeout** — 540 seconds, six times the time limit, so a message is not handed to a
  second invocation while the first still runs. A failed message stays hidden until it runs out.
- **Retries** — none: `maxReceiveCount` is 1, so a crashed message, once visible again, goes to
  `AppQuestionDeadLetterQueue` rather than to a second invocation, and stays there for 14 days.
  A crash is a bug to look at, not a transient to retry through, since the consumer already
  absorbs a failed reading and a failed send. The message, holding the user's `sub` and day,
  waits there to be redriven by hand once the cause is fixed; the rerun finds the chat the
  crashed run stored — a recap answers it, a debrief leaves it.

## Delivery and failures

Every message either function sends goes through one choke point, `_send`, which delivers over
Telegram when that channel is active and over SES email. A failed delivery is logged and the job
continues with the remaining users, so one unreachable user cannot starve the rest of the pool. A
message SES refuses outright is kept in the undelivered table for the user to read in the app.

The recap's reading is the only part of the recap that can go missing: a deployment configuring
no answering service, and one that fails to answer, both still mail the findings and still leave
the recap in the transcript for the user to follow up themselves. A debrief without an answer has
nothing to send: a service that fails to answer costs the whole debrief, logged against the user,
and a redriven message finds the day's chat already stored and does nothing again.
