// SupportFlow/screens/WelcomeMessageScreen.tsx
import React from "react";
import Button from "../../Button/Button";
import ButtonFrame from "../../Button/ButtonFrame";
import { useGame } from "../../../hooks/useGame";

interface WelcomeMessageScreenProps {
  loginState?: string;
  loginStreak?: number;
  loginRewardXp?: number;
  daysLoggedIn?: number;
  onStart?: () => void;
  onSupport?: () => void;
}

const FALLBACK_MESSAGE = "Welcome back! You showed up today.";

// Never mentions a streak ending, a gap, or time away: a player coming back
// after a break sees the total they've built up instead.
function getWelcomeMessage(loginState: string | undefined, loginStreak = 0, daysLoggedIn = 0): string {
  switch (loginState) {
    case "first_login_ever":
      return "Welcome to Progress RPG. Let's get started!";
    case "streak_continues":
      return loginStreak > 1 ? `Welcome back! That's ${loginStreak} days in a row.` : FALLBACK_MESSAGE;
    case "streak_reset":
      return daysLoggedIn > 1 ? `Welcome back! You've shown up on ${daysLoggedIn} days.` : FALLBACK_MESSAGE;
    default:
      return FALLBACK_MESSAGE;
  }
}

export default function WelcomeMessageScreen({
  loginState,
  loginStreak,
  loginRewardXp,
  daysLoggedIn,
  onStart,
  onSupport,
}: WelcomeMessageScreenProps) {
  const { activityTimer } = useGame();
  const hasSession = ["active", "paused", "waiting"].includes(activityTimer.status);
  const message = getWelcomeMessage(loginState, loginStreak, daysLoggedIn);

  return (
    <div>
      <p>{message}</p>
      {Number(loginRewardXp) > 0 ? <p>You earned +{loginRewardXp} XP from today's login.</p> : null}
      <ButtonFrame>
        <Button onClick={onStart}>{hasSession ? "Continue" : "Start"}</Button>
        <Button onClick={onSupport}>Get support</Button>
      </ButtonFrame>
    </div>
  );
}
