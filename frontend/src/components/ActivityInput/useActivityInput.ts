import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useGame } from "../../hooks/useGame";
import { useEntitySearchCache } from "../../hooks/useEntitySearchCache";
import { useSupportFlow } from "../../hooks/useSupportFlow";
import { useFeatureFlag } from "../../hooks/useFeatureFlag";
import { DAILY_GOALS_QUERY_KEY } from "../../hooks/usePlayer";
import type { PlayerActivity } from "../../types";
import { playLimitReachedSound, primeAudio } from "../../utils/sounds";
import { formatDuration } from "../../utils/formatUtils";

/**
 * Minimal handle the hook needs from the activity name input: enough to blur
 * it, nothing more. Structural rather than `HTMLInputElement` so this module
 * stays free of DOM types — a React Native `TextInput` satisfies it too
 * (#569/#574).
 */
export interface BlurrableInput {
  blur: () => void;
}

/** Populated on stop when `results_mode` is on, instead of opening the SupportFlow modal. */
export interface ResultsData {
  activityId: number | null;
  activityName: string | null;
  xpGained: number | null;
  baseXp: number | null;
  xpMultiplier: number | null;
  taskXpMultiplier: number | null;
  levelUps: number[];
  isAutoStopped: boolean;
  showUpgradePrompt: boolean;
  elapsedSeconds: number | null;
  taskId: number | null;
}

interface SelectedEntity {
  name: string;
  id?: number | string | null;
  taskId?: number | null;
  source?: string;
}

type CacheEntry = string | (Partial<PlayerActivity> & { isOptimistic?: boolean; frequency?: number });

function resolveSelectedTaskId(entity: SelectedEntity): number | null {
  if (entity?.source !== "task") return null;

  if (entity?.taskId !== null && entity?.taskId !== undefined) {
    return entity.taskId;
  }

  if (typeof entity?.id === "number") {
    return entity.id;
  }

  if (typeof entity?.id === "string" && /^\d+$/.test(entity.id)) {
    return parseInt(entity.id, 10);
  }

  return null;
}

function parseCompletionResponse(completion: Awaited<ReturnType<ReturnType<typeof useGame>["activityTimer"]["stop"]>>, fallbackElapsed: number) {
  const completionRaw = completion as Record<string, unknown> | null;

  return {
    xpGained: completionRaw?.xp_gained != null ? Number(completionRaw.xp_gained) : null,
    baseXp: completionRaw?.base_xp != null ? Number(completionRaw.base_xp) : null,
    xpMultiplier: completionRaw?.xp_multiplier != null ? Number(completionRaw.xp_multiplier) : null,
    taskXpMultiplier:
      completionRaw?.task_xp_multiplier != null ? Number(completionRaw.task_xp_multiplier) : null,
    levelUps: Array.isArray(completionRaw?.level_ups) ? (completionRaw.level_ups as number[]) : [],
    elapsedSeconds:
      completionRaw?.duration_seconds != null ? Number(completionRaw.duration_seconds) : fallbackElapsed,
  };
}

function useWelcomeMessageEffect({
  showLoginMoment,
  markLoginMomentSeen,
  isFlowOpen,
  loginState,
  loginStreak,
  loginRewardXp,
  daysLoggedIn,
  openWelcomeMessage,
}: {
  showLoginMoment: boolean;
  markLoginMomentSeen: () => void;
  isFlowOpen: boolean;
  loginState: string;
  loginStreak: number;
  loginRewardXp: number;
  daysLoggedIn: number;
  openWelcomeMessage: (args: {
    loginState: string;
    loginStreak: number;
    loginRewardXp: number;
    daysLoggedIn: number;
  }) => void;
}) {
  useEffect(() => {
    // A new day can begin in a tab with the modal already open (a reward, or
    // a half-typed activity). Wait for it to close rather than replace it.
    if (!showLoginMoment || isFlowOpen) return;

    openWelcomeMessage({ loginState, loginStreak, loginRewardXp, daysLoggedIn });
    // Marked on open, not on close, so reloading doesn't repeat it.
    markLoginMomentSeen();
  }, [
    showLoginMoment,
    markLoginMomentSeen,
    isFlowOpen,
    loginState,
    loginStreak,
    loginRewardXp,
    daysLoggedIn,
    openWelcomeMessage,
  ]);
}

function useAutoStopCompletionEffect({
  autoStopCompletion,
  clearAutoStopCompletion,
  refreshAfterActivityChange,
  isPremium,
  openActivityReward,
  setName,
  resultsModeEnabled,
  setResultsData,
}: {
  autoStopCompletion: ReturnType<typeof useGame>["activityTimer"]["autoStopCompletion"];
  clearAutoStopCompletion: ReturnType<typeof useGame>["activityTimer"]["clearAutoStopCompletion"];
  refreshAfterActivityChange: (completedTaskId?: number | null) => Promise<void>;
  isPremium: boolean;
  openActivityReward: ReturnType<typeof useSupportFlow>["openActivityReward"];
  setName: (value: string) => void;
  resultsModeEnabled: boolean;
  setResultsData: (data: ResultsData) => void;
}) {
  useEffect(() => {
    if (!autoStopCompletion) return;

    let cancelled = false;
    const completion = autoStopCompletion;

    async function handleAutoStopCompletion() {
      setName("");
      await refreshAfterActivityChange();

      if (cancelled) return;

      playLimitReachedSound();

      const isFreeLimitAutoStop = completion.stopReason === "free_limit";

      // Auto-stop completions never carry a task id (parity with the
      // pre-existing SupportFlow reward, which also omitted it here).
      if (resultsModeEnabled) {
        setResultsData({
          activityId: null,
          activityName: completion.activityName,
          xpGained: completion.xpGained,
          baseXp: completion.baseXp,
          xpMultiplier: completion.xpMultiplier,
          taskXpMultiplier: completion.taskXpMultiplier,
          levelUps: completion.levelUps,
          isAutoStopped: true,
          showUpgradePrompt: !isPremium && isFreeLimitAutoStop,
          elapsedSeconds: completion.elapsedSeconds,
          taskId: null,
        });
      } else {
        openActivityReward({
          xpGained: completion.xpGained,
          baseXp: completion.baseXp,
          xpMultiplier: completion.xpMultiplier,
          taskXpMultiplier: completion.taskXpMultiplier,
          levelUps: completion.levelUps,
          isAutoStopped: true,
          showUpgradePrompt: !isPremium && isFreeLimitAutoStop,
          activityName: completion.activityName,
          elapsedSeconds: completion.elapsedSeconds,
        });
      }
      clearAutoStopCompletion();
    }

    handleAutoStopCompletion();

    return () => {
      cancelled = true;
    };
  }, [
    autoStopCompletion,
    clearAutoStopCompletion,
    refreshAfterActivityChange,
    isPremium,
    openActivityReward,
    setName,
    resultsModeEnabled,
    setResultsData,
  ]);
}

export function useActivityInput() {
  const {
    activityTimer,
    fetchPlayerAndCharacter,
    fetchCharacterCurrent,
    fetchActivities,
    loginState,
    loginStreak,
    loginRewardXp,
    daysLoggedIn,
    showLoginMoment,
    markLoginMomentSeen,
    player,
    freeTimerLimitSeconds,
  } = useGame();

  const { currentActivity, status, canResume, stop, startActivity, labelActivity, resume, discard, elapsed, limitSeconds, autoStopCompletion, clearAutoStopCompletion } =
    activityTimer;

  const isPremium = Boolean(player?.is_premium);
  const queryClient = useQueryClient();
  const { addEntityToCache } = useEntitySearchCache("activity");
  const resultsModeEnabled = useFeatureFlag("results_mode");

  const [name, setName] = useState("");
  const [isEditingLabel, setIsEditingLabel] = useState(false);
  const [resultsData, setResultsData] = useState<ResultsData | null>(null);

  const exitResults = useCallback(() => setResultsData(null), []);

  // Escape-to-cancel calls `.blur()` synchronously (to move focus off the
  // input immediately), but that fires before React flushes isEditingLabel's
  // state update — so the blur handler's closure still sees the pre-cancel
  // state and would wrongly treat the cancel as a commit. This flag records
  // "the last exit from edit mode was a cancel" so the blur handler can
  // distinguish it, without relying on state-update timing.
  const justCancelledLabelEditRef = useRef(false);

  const {
    openWelcomeMessage,
    openActivityReward,
    openSupportMode,
    flowState,
    flowDispatch,
    handleConfirmActivity,
  } = useSupportFlow({
    onStartActivity: async ({ activityText, durationSeconds, taskId }) => {
      const parsedDuration = Number(durationSeconds);
      const hasCustomDuration = Number.isFinite(parsedDuration) && parsedDuration > 0;

      let resolvedLimitSeconds: number | null = null;
      let limitReason: string | null = null;

      if (isPremium) {
        resolvedLimitSeconds = hasCustomDuration ? parsedDuration : null;
      } else if (!hasCustomDuration) {
        resolvedLimitSeconds = freeTimerLimitSeconds;
        limitReason = "free_limit";
      } else if (parsedDuration > freeTimerLimitSeconds) {
        resolvedLimitSeconds = freeTimerLimitSeconds;
        limitReason = "free_limit";
      } else {
        resolvedLimitSeconds = parsedDuration;
        limitReason = "preset_limit";
      }

      await startActivity({ text: activityText, limitSeconds: resolvedLimitSeconds, limitReason, taskId });
    },
  });

  // Two different questions, which used to share one flag. `isActive` is
  // "is the timer ticking"; `hasSession` is "is there a session in progress
  // at all", which a paused one still is. Treating a paused session as no
  // session is what made pausing destructive: the next start would call
  // set_activity and wipe the banked time.
  //
  // "waiting" is the backend's real, load-bearing state between set_activity
  // (assigns the activity) and start (starts the clock) - two separate API
  // calls made back-to-back by a single Start click. A WebSocket push can
  // report "waiting" in the gap between them. Without this branch, hasSession
  // briefly went false and the UI reverted to the pre-Start screen, which
  // could swallow a click made during that window (e.g. on Planning mode's
  // "Add task" button).
  const isActive = status === "active";
  const isPaused = status === "paused";
  const isWaiting = status === "waiting";
  const hasSession = isActive || isPaused || isWaiting;
  // While actively editing (click-to-edit), `name` is the single source of
  // truth — including when the user has deleted it down to "". Falling back
  // to `currentActivity?.name` unconditionally here meant selecting all text
  // in the input and pressing Backspace/Delete would visibly "undo" itself:
  // `name` became "", so this fell back to the still-uncommitted old name.
  // Outside of active editing, the fallback is still needed (e.g. showing
  // the labelled activity's name before edit mode's own state has caught up).
  const inputValue = hasSession ? (isEditingLabel ? name : name || currentActivity?.name || "") : name;
  const isUnlabelled = hasSession && !(currentActivity?.name ?? currentActivity?.text ?? "").trim();

  // Ref callback rather than a bare ref object so the type stays structural
  // (BlurrableInput) while still being assignable to a DOM `ref` prop.
  const activityInputRef = useRef<BlurrableInput | null>(null);
  const setActivityInputRef = useCallback((node: BlurrableInput | null) => {
    activityInputRef.current = node;
  }, []);

  useWelcomeMessageEffect({
    showLoginMoment,
    markLoginMomentSeen,
    isFlowOpen: flowState.isOpen,
    loginState,
    loginStreak,
    loginRewardXp,
    daysLoggedIn,
    openWelcomeMessage,
  });

  // Dismiss the mobile keyboard once the timer starts running. This used to
  // blur `document.activeElement` — whatever happened to be focused anywhere
  // on the page, which is both a global DOM reach-around and imprecise. The
  // component hands us a ref to the activity input itself, so blur exactly
  // that; if it has already unmounted (the unified timer swaps it for the
  // label display on start), unmounting blurred it anyway.
  useEffect(() => {
    if (isActive) {
      activityInputRef.current?.blur();
    }
  }, [isActive]);

  // Shared by the manual stop, the "submit & open support" stop, and the
  // auto-stop effect — all three stop or complete an activity and then need
  // the same player/character/activity data refreshed before showing a
  // reward or continuing the flow.
  const refreshAfterActivityChange = useCallback(
    async (completedTaskId: number | null = null) => {
      try {
        await Promise.all([
          fetchPlayerAndCharacter(),
          fetchCharacterCurrent(),
          fetchActivities(),
          queryClient.invalidateQueries({ queryKey: DAILY_GOALS_QUERY_KEY }),
          completedTaskId ? queryClient.invalidateQueries({ queryKey: ["tasks"] }) : Promise.resolve(),
        ]);
      } catch (err) {
        console.error("[ActivityInput] Failed to refresh activity state:", err);
      }
    },
    [fetchActivities, fetchCharacterCurrent, fetchPlayerAndCharacter, queryClient],
  );

  useAutoStopCompletionEffect({
    autoStopCompletion,
    clearAutoStopCompletion,
    refreshAfterActivityChange,
    isPremium,
    openActivityReward,
    setName,
    resultsModeEnabled,
    setResultsData,
  });

  // Starts a brand-new timer (no timer currently running). Shared by every
  // "not active" branch below — selecting a suggestion, creating a new
  // entry, submitting free text, or the blank-start button.
  const startNewActivity = useCallback(
    async (text: string, options?: { taskId?: number | null; cacheEntry?: CacheEntry; allowBlank?: boolean }) => {
      // Guards against a stale Results screen lingering into the next activity.
      setResultsData(null);
      setName(text);
      if (options?.cacheEntry !== undefined) addEntityToCache(options.cacheEntry);

      const payload: Parameters<typeof startActivity>[0] = {
        text,
        limitSeconds: isPremium ? null : freeTimerLimitSeconds,
      };
      if (options?.taskId !== undefined) payload.taskId = options.taskId;
      if (options?.allowBlank !== undefined) payload.allowBlank = options.allowBlank;

      await startActivity(payload);
    },
    [addEntityToCache, freeTimerLimitSeconds, isPremium, startActivity],
  );

  // Relabels the currently-running timer. Shared by the unified select/submit
  // handlers' "already active" branch and by click-to-edit's commit path.
  const labelRunningActivity = useCallback(
    async (label: string, taskId: number | null, cacheEntry?: CacheEntry) => {
      setName(label);
      if (cacheEntry !== undefined) addEntityToCache(cacheEntry);
      await labelActivity(label, taskId);
      setIsEditingLabel(false);
    },
    [addEntityToCache, labelActivity],
  );

  /**
   * Pick a paused session back up. Nothing is lost if this fails - the
   * banked time stays paused and the player can try again.
   */
  const handleResume = useCallback(async () => {
    primeAudio();
    try {
      await resume();
    } catch (err) {
      console.error("[ActivityInput] Failed to resume timer:", err);
    }
  }, [resume]);

  /**
   * Throw a paused session away without submitting it. Confirmation is the
   * caller's business; this is the destructive half.
   */
  const handleDiscard = useCallback(async () => {
    try {
      await discard();
      setName("");
      await refreshAfterActivityChange();
    } catch (err) {
      console.error("[ActivityInput] Failed to discard timer:", err);
    }
  }, [discard, refreshAfterActivityChange]);

  const handleToggle = useCallback(async () => {
    primeAudio();

    // Submitting is the main action for a paused session too, not just a
    // running one - stop() banks from the same elapsed value either way.
    if (hasSession) {
      const completedActivityName = (name || currentActivity?.name || "").trim();
      const completedTaskId = currentActivity?.taskId ?? null;
      const completedActivityId = currentActivity?.id ?? null;
      const localElapsed = elapsed;

      let completion: Awaited<ReturnType<typeof stop>> = null;
      try {
        completion = await stop({ activityName: completedActivityName });
      } catch (err) {
        console.error("[ActivityInput] Failed to stop timer:", err);
      }

      const {
        xpGained,
        baseXp,
        xpMultiplier,
        taskXpMultiplier,
        levelUps,
        elapsedSeconds,
      } = parseCompletionResponse(completion, localElapsed);

      setName("");
      await refreshAfterActivityChange(completedTaskId);

      playLimitReachedSound();

      if (resultsModeEnabled) {
        setResultsData({
          activityId: completedActivityId,
          activityName: completedActivityName || null,
          xpGained,
          baseXp,
          xpMultiplier,
          taskXpMultiplier,
          levelUps,
          isAutoStopped: false,
          showUpgradePrompt: !isPremium,
          elapsedSeconds,
          taskId: completedTaskId,
        });
      } else {
        openActivityReward({
          xpGained,
          baseXp,
          xpMultiplier,
          taskXpMultiplier,
          levelUps,
          isAutoStopped: false,
          showUpgradePrompt: !isPremium,
          activityName: completedActivityName || null,
          elapsedSeconds,
          taskId: completedTaskId,
        });
      }
      return;
    }

    if (!name.trim()) return;
    await startNewActivity(name.trim(), { cacheEntry: name.trim() });
  }, [
    currentActivity?.id,
    currentActivity?.name,
    currentActivity?.taskId,
    elapsed,
    hasSession,
    isPremium,
    name,
    openActivityReward,
    refreshAfterActivityChange,
    resultsModeEnabled,
    startNewActivity,
    stop,
  ]);

  const handleBlankStart = useCallback(async () => {
    primeAudio();
    await startNewActivity("", { allowBlank: true });
  }, [startNewActivity]);

  const handleSelectActivity = useCallback(
    async (activity: SelectedEntity) => {
      await startNewActivity(activity.name, {
        taskId: resolveSelectedTaskId(activity),
        cacheEntry: activity as unknown as CacheEntry,
      });
    },
    [startNewActivity],
  );

  const handleCreateActivity = useCallback(
    async (activityName: string) => {
      await startNewActivity(activityName, { cacheEntry: activityName });
    },
    [startNewActivity],
  );

  // Selecting a list item: starts a timer if none is running, otherwise
  // attaches (or re-attaches) the selected label to the running timer —
  // covers both unlabelled->labelled and relabelling an already-labelled
  // timer, and is also what click-to-edit's blur/select path uses.
  const handleUnifiedSelect = useCallback(
    async (activity: SelectedEntity) => {
      if (!hasSession) {
        await handleSelectActivity(activity);
        return;
      }

      await labelRunningActivity(activity.name, resolveSelectedTaskId(activity), activity as unknown as CacheEntry);
    },
    [handleSelectActivity, hasSession, labelRunningActivity],
  );

  // Submitting free text: starts a timer if none is running, otherwise
  // relabels the running timer (including clearing the label if blank —
  // see handleLabelBlur).
  const handleUnifiedSubmit = useCallback(
    async (activityName: string) => {
      const trimmedName = activityName.trim();

      if (!hasSession) {
        if (!trimmedName) return;
        await handleCreateActivity(trimmedName);
        return;
      }

      await labelRunningActivity(trimmedName, null, trimmedName ? trimmedName : undefined);
    },
    [handleCreateActivity, hasSession, labelRunningActivity],
  );

  // Click-to-edit: clicking the running-labelled activity name pre-fills
  // the input with the current name and drops into the unlabelled layout.
  const startEditingLabel = useCallback(() => {
    setName(currentActivity?.name ?? currentActivity?.text ?? "");
    setIsEditingLabel(true);
  }, [currentActivity?.name, currentActivity?.text]);

  const handleLabelBlur = useCallback(async () => {
    await handleUnifiedSubmit(name);
    setIsEditingLabel(false);
  }, [handleUnifiedSubmit, name]);

  // Escape discards the edit — no labelActivity call, name reverts to
  // whatever the timer is currently actually labelled.
  const handleLabelCancel = useCallback(() => {
    justCancelledLabelEditRef.current = true;
    setName(currentActivity?.name ?? currentActivity?.text ?? "");
    setIsEditingLabel(false);
  }, [currentActivity?.name, currentActivity?.text]);

  // Consumed by the wrapper's blur handler to tell a genuine commit-blur
  // apart from the blur that Escape-cancel triggers synchronously.
  const consumeJustCancelledLabelEdit = useCallback(() => {
    if (!justCancelledLabelEditRef.current) return false;
    justCancelledLabelEditRef.current = false;
    return true;
  }, []);

  // Called when user confirms the "submit active timer?" AlertDialog in ActivityInput.
  const submitAndOpenSupport = useCallback(async () => {
    const completedActivityName = (name || currentActivity?.name || currentActivity?.text || "").trim();

    try {
      await stop({ activityName: completedActivityName });
    } catch (err) {
      console.error("[ActivityInput] Failed to submit active timer before Task Support:", err);
      return;
    }

    setName("");
    await refreshAfterActivityChange();

    openSupportMode();
  }, [
    currentActivity?.name,
    currentActivity?.text,
    name,
    openSupportMode,
    refreshAfterActivityChange,
    stop,
  ]);

  const formattedElapsed =
  formatDuration(elapsed)

  const formattedLimit = useMemo(() => {
    if (typeof limitSeconds !== "number" || limitSeconds <= 0) {
      return null;
    }

    return `${Math.floor(limitSeconds / 60)}:${(limitSeconds % 60).toString().padStart(2, "0")}`;
  }, [limitSeconds]);

  const showAutoStopWarning = useMemo(() => {
    if (typeof limitSeconds !== "number" || limitSeconds <= 0) return false;

    const warningThresholdSeconds = limitSeconds * 0.9;
    return isActive && elapsed >= warningThresholdSeconds && elapsed < limitSeconds;
  }, [elapsed, isActive, limitSeconds]);

  return {
    name,
    setName,
    setActivityInputRef,
    isActive,
    isPaused,
    isWaiting,
    hasSession,
    canResume,
    isUnlabelled,
    isEditingLabel,
    inputValue,
    taskId: currentActivity?.taskId ?? null,
    activityCatalogId: currentActivity?.activity ?? null,
    elapsed,
    formattedElapsed,
    formattedLimit,
    showAutoStopWarning,
    flowState,
    flowDispatch,
    handleConfirmActivity,
    handleToggle,
    handleResume,
    handleDiscard,
    handleBlankStart,
    handleSelectActivity,
    handleCreateActivity,
    handleUnifiedSelect,
    handleUnifiedSubmit,
    startEditingLabel,
    handleLabelBlur,
    handleLabelCancel,
    consumeJustCancelledLabelEdit,
    submitAndOpenSupport,
    openSupportMode,
    isPremium,
    resultsData,
    exitResults,
  };
}
