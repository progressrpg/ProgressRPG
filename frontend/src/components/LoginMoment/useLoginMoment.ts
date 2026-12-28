import { useCallback, useContext, useEffect } from "react";
import { TutorialOpenContext } from "../../context/tutorialOpenContext";
import { useAppConfig } from "../../hooks/useAppConfig";
import { useFeatureFlag } from "../../hooks/useFeatureFlag";
import { useGame } from "../../hooks/useGame";
import { canPlayLoginFade } from "./loginFade";

interface UseLoginMomentOptions {
  /** The support flow modal, which the welcome message uses, is already open. */
  isFlowOpen: boolean;
  openWelcomeMessage: (args: {
    loginState: string;
    loginStreak: number;
    loginRewardXp: number;
    daysLoggedIn: number;
  }) => void;
}

/** Whether today's login moment should be happening, and whether it fades. */
export function useLoginMomentDue({ isFlowOpen = false } = {}) {
  const { player, showLoginMoment } = useGame();
  const isTutorialOpen = useContext(TutorialOpenContext);
  const fadeEnabled = useFeatureFlag("login_moment");
  const { isPending, failureCount } = useAppConfig();

  // The server's flags arrive with the app config, so wait for it, but don't
  // hold the message up through retries if it fails.
  const flagsReady = !isPending || failureCount > 0;

  // `player` is set just after the first render, and both the tutorial and the
  // flag depend on it. A new day can also begin in a tab with the modal already
  // open (a reward, or a half-typed activity): wait rather than replace it.
  const isDue =
    showLoginMoment && Boolean(player) && flagsReady && !isTutorialOpen && !isFlowOpen;
  const isFading = isDue && fadeEnabled && canPlayLoginFade();

  return { isDue, isFading };
}

/**
 * The first visit of the day: the page fades from grey to colour (where the
 * flag, browser and motion settings allow), then the welcome message opens.
 * Render `<LoginMomentFade onDone={finishFade} />` while `isFading`.
 */
export function useLoginMoment({ isFlowOpen, openWelcomeMessage }: UseLoginMomentOptions) {
  const { markLoginMomentSeen, loginState, loginStreak, loginRewardXp, daysLoggedIn } = useGame();
  const { isDue, isFading } = useLoginMomentDue({ isFlowOpen });

  const openMessage = useCallback(() => {
    openWelcomeMessage({ loginState, loginStreak, loginRewardXp, daysLoggedIn });
    // Marked when the message opens: a reload after that doesn't repeat it, but
    // one part-way through the fade doesn't lose the message.
    markLoginMomentSeen();
  }, [
    openWelcomeMessage,
    loginState,
    loginStreak,
    loginRewardXp,
    daysLoggedIn,
    markLoginMomentSeen,
  ]);

  useEffect(() => {
    if (isDue && !isFading) openMessage();
  }, [isDue, isFading, openMessage]);

  return { isFading, finishFade: openMessage };
}
