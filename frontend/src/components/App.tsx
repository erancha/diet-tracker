import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { alertMessage, type Api } from "../api";
import { crossesScoreBound, crossingNotice, YESTERDAY_WORD } from "../violations";
import type { AppConfigFile, NewMeal, WeightPayload } from "../types";
import { beforeDailyCutoff, expandWeightSection, isoDate, yesterdayOf } from "../dates";
import { lastStepRises, TARGET_UNSET_NOTICE } from "../weight";
import { isFirstVisit } from "../firstVisit";
import { signInCrossedDays } from "../signInBreach";
import { storeCondensedView, storedCondensedView } from "../viewMode";
import { useExpandedGradeLabels } from "../gradeLabels";
import { AdminSection } from "./AdminSection";
import { Alerts, type AlertItem } from "./Alerts";
import { Chat } from "./Chat";
import { CollapsibleSection } from "./CollapsibleSection";
import { DayTracker } from "./DayTracker";
import { DayView } from "./DayView";
import { Header } from "./Header";
import { HistoryTable } from "./HistoryTable";
import { TrendChart } from "./TrendChart";
import { advanceFoldAll, FoldAllContext, useFoldAllEffect, type FoldAllCommand } from "./useFoldAll";
import { useWindDownFold } from "./useWindDownFold";
import { useTargetUnsetFlash } from "./useTargetUnsetFlash";
import { useWelcomeIntro } from "./useWelcomeIntro";
import { WeightSection } from "./WeightSection";
import { Welcome } from "./Welcome";

// Top-level screen: owns every server read and mutation except the chat's and the admin panel's,
// the alert strip, and the menu's condensed/full view command. The day-close grace bounds come
// from app.json, the file the API also reads, so both ends enforce one window. Whether the
// account has recorded anything is read once here, so the greeting, the weight section's fold
// and the first-visit intro cannot disagree about it.
export function App({ email, api, firstMealHour, mealGapHours, isAdmin, isDev, chatAvailable,
                      onSignOut }: {
  email: string; api: Api; firstMealHour: number; mealGapHours: number;
  isAdmin: boolean;
  // Whether the signed-in account is the developer's, which is what the app's readings of itself
  // are shown to; see devEmail in config.ts.
  isDev: boolean;
  // Whether this deployment configures the service answering chat questions. False withholds the
  // chat section and the panels' controls whose only action is to ask it something.
  chatAvailable: boolean;
  onSignOut: () => void;
}) {
  const queryClient = useQueryClient();
  // Read on every render, so a days payload refetched past midnight is placed against the same
  // calendar it was fetched on.
  const now = new Date();
  const todayStr = isoDate(now);
  const yesterdayStr = isoDate(yesterdayOf(now));

  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  // Stable so the alert strip's dismissal timer is not restarted by every re-render of this screen.
  const dismissAlerts = useCallback(() => setAlerts([]), []);
  const greeted = useRef(false);

  const configQuery = useQuery({
    queryKey: ["app-config"],
    queryFn: async (): Promise<AppConfigFile> => {
      const response = await fetch("app.json");
      if (!response.ok) throw new Error(`app.json → ${response.status}`);
      return response.json();
    },
    staleTime: Infinity,
  });
  const historyQuery = useQuery({ queryKey: ["days"], queryFn: api.getDays });
  const weightQuery = useQuery({ queryKey: ["weight"], queryFn: api.getWeight });

  // The view the account signed off with last time, seeding every state the view command
  // governs. Read once at mount: from here on the command itself carries the current view.
  const [openedCondensed] = useState(storedCondensedView);

  // The trends section's fold. On an account with nothing recorded the panel is empty axes, so
  // after a short look it winds down to its title line; the first recorded day or meal disarms
  // the countdown.
  const emptyTrends = historyQuery.data !== undefined
    && historyQuery.data.days.length === 0 && historyQuery.data.today.meals.length === 0;
  const trendsFold = useWindDownFold(emptyTrends, openedCondensed);

  // The first-visit intro: which of its stages the one-shot walk-through stands on. Runs only
  // for an account that has recorded nothing, read here — before the data settles the page — so
  // the reading guards itself the way emptyTrends does above.
  const intro = useWelcomeIntro(!isAdmin
    && historyQuery.data !== undefined && weightQuery.data !== undefined
    && isFirstVisit(historyQuery.data, weightQuery.data));
  // The target-weight nag for an account that has started but never set a target: the intro's
  // closing stage flashes the same line for a first visit, so the nag yields to it.
  const targetFlash = useTargetUnsetFlash(!isAdmin && intro === null
    && historyQuery.data !== undefined && weightQuery.data !== undefined
    && weightQuery.data.target === null);

  // The menu's condensed/full view command, broadcast through FoldAllContext to the sections
  // that hold their own collapsed state; the trends fold, held right here above the provider,
  // takes it directly. The day tracker and the chat section stand outside the command — the
  // tracker is the page's working surface and the chat keeps its composer on screen, folding
  // only its earlier chats — so both keep their own hand-toggled folds.
  const [foldAll, setFoldAll] = useState<FoldAllCommand>({ gen: 0, collapsed: openedCondensed });
  // The menu's other display setting, how much of a grade's name the journal spells out, held
  // here so the tracker and a history day's view read the same density.
  const [expandLabels, setExpandLabels] = useExpandedGradeLabels();
  const [chatCollapsed, setChatCollapsed] = useState(false);
  // The chat section sits last on the page, so its heading is read from the bottom of the screen
  // and what it opens lands below the fold. Opened from that heading, the section is brought to
  // the top once its body has mounted; opened by a command, the chat itself walks to the answer.
  const chatSection = useRef<HTMLElement>(null);
  const [reachChat, setReachChat] = useState(false);
  useEffect(() => {
    if (!reachChat || chatCollapsed) return;
    chatSection.current!.scrollIntoView({ behavior: "smooth", block: "start" });
    setReachChat(false);
  }, [reachChat, chatCollapsed]);
  // A question another panel asked the chat to send, until the chat takes it. Opening the chat
  // section is part of asking: the chat mounts with the command and the answer lands in view.
  const [askCommand, setAskCommand] = useState<string | null>(null);
  const askChat = (question: string) => {
    setChatCollapsed(false);
    setAskCommand(question);
  };
  // A next-meal recommendation the tracker asked for, stamped per press so two presses are two
  // commands, until the chat takes it.
  const [recommendCommand, setRecommendCommand] = useState<number | null>(null);
  const recommendNextMeal = () => {
    setChatCollapsed(false);
    setRecommendCommand(Date.now());
  };
  useFoldAllEffect(foldAll, trendsFold.set);
  // The trends section opens on graphs tall enough to push its history table below the fold, so
  // a hand opening it from the heading or the summary line is brought down to the table once
  // the body has mounted; the menu's view command opens the section without moving the page.
  const historyTable = useRef<HTMLDivElement>(null);
  const [reachHistory, setReachHistory] = useState(false);
  useEffect(() => {
    if (!reachHistory || trendsFold.collapsed) return;
    historyTable.current!.scrollIntoView({ behavior: "smooth", block: "nearest" });
    setReachHistory(false);
  }, [reachHistory, trendsFold.collapsed]);
  const toggleTrends = () => {
    setReachHistory(trendsFold.collapsed);
    trendsFold.toggle();
  };

  // The history row whose read-only day view is open, or null when none is.
  const [viewedDate, setViewedDate] = useState<string | null>(null);
  const viewedDayQuery = useQuery({
    queryKey: ["day", viewedDate],
    queryFn: () => api.getDay(viewedDate!),
    enabled: viewedDate !== null,
  });

  // The block the open day view heads, with the history table beneath it.
  const openedDay = useRef<HTMLDivElement>(null);
  // A day view asked for from outside the trends section, still to be brought on screen. The
  // scroll waits on both the fold opening and the day's meals arriving, since the view mounts
  // only then and would otherwise shift out from under it.
  const [reachOpenedDay, setReachOpenedDay] = useState(false);
  useEffect(() => {
    if (!reachOpenedDay || trendsFold.collapsed || viewedDayQuery.isPending) return;
    openedDay.current!.scrollIntoView({ behavior: "smooth", block: "start" });
    setReachOpenedDay(false);
  }, [reachOpenedDay, trendsFold.collapsed, viewedDayQuery.isPending]);

  // The way to yesterday the opening banner offers: the same read-only view a history row opens,
  // in the same place — which means opening the trends fold it lives in and reaching it. The
  // banner goes with the press, its word having been followed, so its own scroll into view does
  // not fight this one.
  const openYesterdayView = () => {
    setViewedDate(yesterdayStr);
    trendsFold.set(false);
    setReachOpenedDay(true);
    dismissAlerts();
  };

  // The page's opening word: a score bound yesterday or the running day has already crossed.
  // Raised once per visit, since the history reloads on window focus and after every save, and
  // the strip it lands in belongs to whatever the user did last. The admin screen carries no
  // tracking, so none of the surfaces the reminder points at stand on it.
  useEffect(() => {
    const config = configQuery.data;
    const history = historyQuery.data;
    if (greeted.current || isAdmin || config === undefined || history === undefined) return;
    greeted.current = true;
    const crossed = signInCrossedDays(config.questionnaire, history);
    if (crossed === null) return;
    // Clears itself: it reports what the chart and the table already mark, rather than
    // anything the user is being asked to act on. Where yesterday is one of the days it names,
    // that word opens yesterday's day view.
    setAlerts([{
      kind: "crossing", message: crossingNotice(crossed), fades: true,
      link: crossed === "today" ? undefined
                                : { word: YESTERDAY_WORD, onClick: openYesterdayView },
    }]);
  }, [isAdmin, configQuery.data, historyQuery.data]);

  const errorAlert = (action: string) => (error: Error) =>
    setAlerts([{ kind: "alert", message: alertMessage(action, error) }]);

  const submitMutation = useMutation({
    mutationFn: api.submitDay,
    onSuccess: (result, { answers }) => {
      // A crossing day is still a saved day, so the confirmation leads either way — the closed
      // tracker would otherwise be the only sign the figures went through.
      const saved = `נשמר לתאריך ${result.date}!`;
      // A score past its bound today is marked in the trend graphs and the table beside the
      // banner, so a clean-day claim there reads as a contradiction; the banner names the crossing
      // instead, as a notice. Any other answer's crossing keeps to its red cell.
      setAlerts(crossesScoreBound(configQuery.data!.questionnaire, answers)
        ? [{ kind: "ok", message: saved },
           { kind: "crossing", message: crossingNotice("today") }]
        : [{ kind: "ok", message: `${saved} אין חריגות היום ✔` }]);
      queryClient.invalidateQueries({ queryKey: ["days"] });
    },
    onError: errorAlert("שמירת היום נכשלה"),
  });

  const deleteMutation = useMutation({
    mutationFn: api.deleteDay,
    onSuccess: (result) => {
      setAlerts([{ kind: "ok", message: `הרשומה של ${result.date} נמחקה` }]);
      // The deleted day's open read-only view would outlive its history row; any other open day
      // is untouched — the tracker's reopen also deletes through here.
      setViewedDate((viewed) => (viewed === result.date ? null : viewed));
      queryClient.invalidateQueries({ queryKey: ["days"] });
    },
    onError: errorAlert("מחיקת הרשומה נכשלה"),
  });

  const mealMutation = useMutation({
    mutationFn: api.addMeal,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["days"] }),
    onError: errorAlert("הוספת הארוחה נכשלה"),
  });

  const updateMealMutation = useMutation({
    mutationFn: ({ date, id, meal }: { date: string; id: string; meal: NewMeal }) =>
      api.updateMeal(date, id, meal),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["days"] }),
    onError: errorAlert("עדכון הארוחה נכשל"),
  });

  const deleteMealMutation = useMutation({
    mutationFn: ({ date, id }: { date: string; id: string }) => api.deleteMeal(date, id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["days"] }),
    onError: errorAlert("מחיקת הארוחה נכשלה"),
  });

  const addWaterMutation = useMutation({
    mutationFn: ({ date, cc }: { date: string; cc: number }) => api.addWater(date, cc),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["days"] }),
    onError: errorAlert("רישום השתיה נכשל"),
  });

  const deleteWaterMutation = useMutation({
    mutationFn: ({ date, id }: { date: string; id: string }) => api.deleteWater(date, id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["days"] }),
    onError: errorAlert("מחיקת השתיה נכשלה"),
  });

  // Every weight mutation replies with the whole weight payload, so the cache takes the reply
  // rather than refetching what the server just handed back.
  const onWeightSuccess = (payload: WeightPayload) => queryClient.setQueryData(["weight"], payload);

  const recordWeightMutation = useMutation({
    mutationFn: api.recordWeight,
    onSuccess: (payload) => {
      onWeightSuccess(payload);
      if (payload.target === null) setAlerts([{ kind: "notice", message: TARGET_UNSET_NOTICE }]);
    },
    onError: errorAlert("שמירת המשקל נכשלה"),
  });

  const setTargetMutation = useMutation({
    mutationFn: api.setWeightTarget,
    onSuccess: onWeightSuccess,
    onError: errorAlert("עדכון משקל היעד נכשל"),
  });

  const deleteWeightMutation = useMutation({
    mutationFn: api.deleteWeight,
    onSuccess: onWeightSuccess,
    onError: errorAlert("מחיקת השקילה נכשלה"),
  });

  const setMutedMutation = useMutation({
    mutationFn: api.setMuted,
    onSuccess: ({ muted }) => {
      setAlerts([{ kind: "ok", message: muted
        ? "ביטלת את ההתראות — לא יישלחו אליך עוד תזכורות במייל או בטלגרם"
        : "ההתראות חזרו לפעול" }]);
      queryClient.invalidateQueries({ queryKey: ["days"] });
    },
    onError: errorAlert("עדכון ההתראות נכשל"),
  });

  const dismissUndeliveredMutation = useMutation({
    mutationFn: api.dismissUndelivered,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["days"] }),
    onError: errorAlert("סגירת ההודעה נכשלה"),
  });

  if (configQuery.isPending || historyQuery.isPending || weightQuery.isPending) {
    return <main>טוען…</main>;
  }
  if (configQuery.isError || historyQuery.isError || weightQuery.isError) {
    const error = (configQuery.error ?? historyQuery.error ?? weightQuery.error)!;
    return <main><div className="alert">{alertMessage("טעינת הנתונים נכשלה", error)}</div></main>;
  }

  const questionnaire = configQuery.data.questionnaire;
  const dayClose = configQuery.data.day_close;
  const data = historyQuery.data;
  // How long the history request took is a reading of the app taken for its developer, so every
  // other account is passed none.
  const loadedInMs = isDev ? data.loadedInMs : null;
  const firstVisit = isFirstVisit(data, weightQuery.data);
  // The one outstanding step that outlives the first visit, so the panel carrying it stands on
  // its own once the tracking steps are done. It also keeps the panel open past the intro: it
  // ends in a button, and folding it would hide the step the user still has to take.
  const mailStep = !data.email_verified;
  // The weight section rests folded, and opens for the two occasions it is the reason the page
  // was loaded: a first visit, and the weigh-in morning while no recent weighing answers it.
  const openWeight = firstVisit
    || expandWeightSection(now, configQuery.data.treat_day.weekday, weightQuery.data.entries);
  // A gain at the newest weighing earns a glance — the section opens on its own for a few
  // seconds — on any other load: an occasion that already opens the section holds it open.
  const glanceWeight = !openWeight && lastStepRises(weightQuery.data.entries);
  const answersByDate = new Map(data.days.map((d) => [d.date, d.answers]));

  // Yesterday's record leaves the deletable set before it leaves the closable one, so a deletion
  // can never outlive the chance to re-close what it removed.
  const beforeDeleteBound = beforeDailyCutoff(now, dayClose.delete_until);
  const deletableDates = new Set(beforeDeleteBound ? [todayStr, yesterdayStr] : [todayStr]);

  // The day the tracker stands on. Yesterday holds it only while its meals still leave something
  // to act on there: closing while its record is missing and the close bound holds, or reopening
  // while its record exists and is still deletable. Past both bounds the tracker is today's.
  const targetsYesterday = data.yesterday.meals.length > 0
    && (answersByDate.has(yesterdayStr)
      ? beforeDeleteBound
      : beforeDailyCutoff(now, dayClose.close_until));
  const activeDay = targetsYesterday ? data.yesterday : data.today;
  const activeDaySubmitted = answersByDate.has(activeDay.date);

  return (
    <>
      <Header email={email} isAdmin={isAdmin} onSignOut={onSignOut} muted={data.muted}
              onSetMuted={(muted) => setMutedMutation.mutate(muted)}
              onFoldAll={() => {
                // The chosen view is what the press switches to — the reading the next sign-in
                // opens on.
                storeCondensedView(!foldAll.collapsed);
                setFoldAll(advanceFoldAll);
              }}
              // The item names the view a press will switch to, read off the last command rather
              // than the sections' scattered states — hand-toggling sections does not rename it.
              nextViewCondensed={!foldAll.collapsed}
              expandLabels={expandLabels} onSetExpandLabels={setExpandLabels}
              undelivered={data.undelivered}
              emailVerified={data.email_verified}
              onDismissUndelivered={(at) => dismissUndeliveredMutation.mutate(at)} />
      <main className={targetFlash ? "target-flash"
        : intro === null || intro === "rest" ? undefined : `intro-${intro}`}>
      <FoldAllContext.Provider value={foldAll}>
        <Alerts items={alerts} onDismiss={dismissAlerts} />
        {!isAdmin && <>
        {(firstVisit || mailStep)
          && <Welcome trackingSteps={firstVisit} mailStep={mailStep}
                      autoFold={!mailStep
                        && (intro === 4 || intro === "rest" || intro === "meal")}
                      onAskChat={chatAvailable ? askChat : undefined} />}
        <WeightSection
          weight={weightQuery.data}
          settings={configQuery.data.weight}
          weighInWeekday={configQuery.data.treat_day.weekday}
          now={now}
          defaultExpanded={openWeight}
          glance={glanceWeight}
          onRecord={(kg) => recordWeightMutation.mutate(kg)}
          onSetTarget={(kg) => setTargetMutation.mutate(kg)}
          onDelete={(date) => deleteWeightMutation.mutate(date)}
          onAskChat={chatAvailable ? askChat : undefined}
        />
        <DayTracker
            questionnaire={questionnaire}
            treatDay={configQuery.data.treat_day}
            day={activeDay}
            expandLabels={expandLabels}
            isToday={!targetsYesterday}
            closed={activeDaySubmitted}
            // Reopening deletes the closed record over the same mutation and windows the history
            // table's delete control uses; the meals survive, so the day is simply open again.
            onReopenDay={() => deleteMutation.mutate(activeDay.date)}
            firstMealHour={firstMealHour}
            mealGapHours={mealGapHours}
            maxMealsPerDay={configQuery.data.meals.max_per_day}
            suggestBeforeHours={configQuery.data.next_meal.suggest_before_hours}
            closeMinWindowHours={dayClose.min_window_hours}
            closeFrom={dayClose.close_from}
            highlightCloseFrom={dayClose.highlight_from}
            stretchesUntil={dayClose.close_until}
            onAddMeal={(meal) => mealMutation.mutate(meal)}
            onUpdateMeal={(id, meal) => updateMealMutation.mutate({ date: activeDay.date, id, meal })}
            onDeleteMeal={(id) => deleteMealMutation.mutate({ date: activeDay.date, id })}
            // Pending covers the days refetch too — onSuccess returns the invalidation promise —
            // so the row's delete control stays locked until the row itself leaves the list.
            deletingMealId={deleteMealMutation.isPending ? deleteMealMutation.variables.id : undefined}
            // Same refetch coverage: the close-day confirm waits until a saved meal is back in
            // the day's list, so the figures it submits count that meal.
            savingMeal={mealMutation.isPending || updateMealMutation.isPending}
            onCloseDay={(answers) => submitMutation.mutate({ answers, date: activeDay.date })}
            waterAmountsCc={configQuery.data.water.amounts_cc}
            waterTarget={configQuery.data.water.target}
            onAddWater={(cc) => addWaterMutation.mutate({ date: activeDay.date, cc })}
            onDeleteWater={(id) => deleteWaterMutation.mutate({ date: activeDay.date, id })}
            // Pending covers the days refetch too — onSuccess returns the invalidation promise —
            // so the water controls stay locked until the day's water is back in the payload.
            waterPending={addWaterMutation.isPending || deleteWaterMutation.isPending}
            onRecommend={chatAvailable ? recommendNextMeal : undefined}
        />
        <CollapsibleSection title="מגמות" collapsed={trendsFold.collapsed}
                            onToggle={toggleTrends}
                            // While folded, a summary line names what the fold holds and opens
                            // it, and the headline trend panel stays on screen below it; open,
                            // the graphs speak for themselves and both withdraw.
                            summary={trendsFold.collapsed && (
                              <>
                                <button type="button" className="disclosure section-summary"
                                        aria-expanded={false} onClick={toggleTrends}>
                                  גרפי מגמה 📈 ונתוני הימים האחרונים 📋
                                </button>
                                <TrendChart questionnaire={questionnaire} days={data.days}
                                            today={data.today} headlineOnly
                                            treatDay={configQuery.data.treat_day}
                                            loadedInMs={loadedInMs} />
                              </>
                            )}
                            className={trendsFold.waning ? "trends section-waning" : "trends"}
                            style={trendsFold.style}>
          <div className={trendsFold.folding ? "section-fold-body section-folding" : "section-fold-body"}>
          <div>
          {/* The panels below the headline are part of the full view the menu commands, so the
              condensed view keeps the stack to its headline even here, with the section open. */}
          <TrendChart questionnaire={questionnaire} days={data.days} today={data.today}
                      headlineOnly={foldAll.collapsed}
                      treatDay={configQuery.data.treat_day}
                      loadedInMs={loadedInMs} />
          <div ref={openedDay}>
          {viewedDate !== null && (
            viewedDayQuery.isPending ? <p>טוען…</p>
            : viewedDayQuery.isError ? <div className="alert">{alertMessage("טעינת היום נכשלה", viewedDayQuery.error)}</div>
            // Keyed by date so switching rows opens the next day on its meal list, not on a
            // breakdown the previous day left open.
            : <DayView key={viewedDate} questionnaire={questionnaire} treatDay={configQuery.data.treat_day}
                      expandLabels={expandLabels}
                       day={viewedDayQuery.data}
                       onClose={() => setViewedDate(null)} />
          )}
          <div ref={historyTable}>
          <HistoryTable
            questionnaire={questionnaire}
            treatDay={configQuery.data.treat_day}
            days={data.days}
            today={todayStr}
            deletableDates={deletableDates}
            viewedDate={viewedDate}
            onDelete={(date) => deleteMutation.mutate(date)}
            onView={setViewedDate}
          />
          </div>
          </div>
          </div>
          </div>
        </CollapsibleSection>
        </>}
        {chatAvailable && (
          <CollapsibleSection className="chat-section" ref={chatSection}
                              title={<>שאלות על <span className="app-name">תוכנית התזונה</span> 🥗</>}
                              collapsed={chatCollapsed}
                              onToggle={() => {
                                setReachChat(chatCollapsed);
                                setChatCollapsed((c) => !c);
                              }}>
            <Chat email={email} api={api} sampleQuestions={configQuery.data.chat.sample_questions}
                  answerPollSeconds={configQuery.data.chat.answer_poll_seconds}
                  defaultTranscriptFolded={openedCondensed}
                  askCommand={askCommand} onAskCommandTaken={() => setAskCommand(null)}
                  recommendCommand={recommendCommand}
                  onRecommendCommandTaken={() => setRecommendCommand(null)}
                  reuseWithinHours={configQuery.data.next_meal.reuse_within_hours} />
          </CollapsibleSection>
        )}
        {isAdmin && <AdminSection api={api} />}
      </FoldAllContext.Provider>
      </main>
    </>
  );
}
