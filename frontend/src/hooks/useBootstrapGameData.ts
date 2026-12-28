import { useCallback, useEffect, useState } from 'react';
import { fetchInfo, markLoginMomentSeen as postLoginMomentSeen, recordVisit } from "../api/gameData";
import { useAuth } from '../context/AuthContext';
import type {
  Player,
  Character,
  ActivityTimerApiData,
  PopulationCentre,
  XpModifier,
  LoginPayload,
  LoginState,
  GameSettings,
} from '../types';

export function useBootstrapGameData() {
  const { isAuthenticated, loading: authLoading } = useAuth();

  const [player, setPlayer] = useState<Player | null>(null);
  const [character, setCharacter] = useState<Character | null>(null);
  const [activityTimerInfo, setActivityTimerInfo] = useState<ActivityTimerApiData | null>(null);
  const [populationCentreInfo, setPopulationCentreInfo] = useState<PopulationCentre | null>(null);
  const [xpMods, setXpMods] = useState<XpModifier[]>([]);
  const [loginState, setLoginState] = useState<LoginState>("none");
  const [loginStreak, setLoginStreak] = useState<number>(0);
  const [loginEventAt, setLoginEventAt] = useState<string | null>(null);
  const [loginRewardXp, setLoginRewardXp] = useState<number>(0);
  const [daysLoggedIn, setDaysLoggedIn] = useState<number>(0);
  const [showLoginMoment, setShowLoginMoment] = useState<boolean>(false);
  const [logicalDayEndsAt, setLogicalDayEndsAt] = useState<string | null>(null);
  const [announcementUnreadCount, setAnnouncementUnreadCount] = useState<number>(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [buildNumber, setBuildNumber] = useState<string>("");
  const [freeTimerLimitSeconds, setFreeTimerLimitSeconds] = useState<number>(1800);
  const [gameSettings, setGameSettings] = useState<GameSettings | null>(null);
  const [onlineCount, setOnlineCount] = useState<number>(0);

  const applyLoginPayload = useCallback((payload: LoginPayload) => {
    setLoginState(typeof payload.login_state === 'string' ? payload.login_state : 'none');
    setLoginStreak(Number(payload.login_streak) || 0);
    setLoginEventAt(payload.login_event_at || null);
    setLoginRewardXp(Number(payload.login_reward_xp) || 0);
    setDaysLoggedIn(Number(payload.days_logged_in) || 0);
    setShowLoginMoment(payload.show_login_moment === true);
    setLogicalDayEndsAt(payload.logical_day_ends_at || null);
  }, []);

  const markLoginMomentSeen = useCallback(() => {
    // Cleared locally first, so leaving the timer page and coming back doesn't
    // repeat it even if the request fails.
    setShowLoginMoment(false);
    postLoginMomentSeen().catch((err) => {
      console.error('[Bootstrap] Error marking login moment seen:', err);
    });
  }, []);

  useEffect(() => {
    if (authLoading) return;

    if (!isAuthenticated) {
      const resetToLoggedOutDefaults = () => {
        setLoginState("none");
        setLoginStreak(0);
        setLoginEventAt(null);
        setLoginRewardXp(0);
        setDaysLoggedIn(0);
        setShowLoginMoment(false);
        setLogicalDayEndsAt(null);
        setLoading(false);
      };
      resetToLoggedOutDefaults();
      return;
    }

    const fetchGameData = async () => {
      try {
        setLoading(true);

        const info = await fetchInfo();
        // console.log("bootstrap info:", info);
        setPlayer(info.player);
        setCharacter(info.character);
        setActivityTimerInfo(info.activity_timer);
        setPopulationCentreInfo(info.population_centre);
        setXpMods(info.xp_mods || []);
        applyLoginPayload(info);
        setAnnouncementUnreadCount(Number(info.announcement_unread_count) || 0);
        setBuildNumber(info.build_number);
        setGameSettings(info.game_settings ?? null);
        setOnlineCount(Number(info.online_count) || 0);
        setFreeTimerLimitSeconds(info.game_settings?.free_timer_limit_seconds ?? info.free_timer_limit_seconds ?? 1800);
      } catch (err) {
        console.error('[Bootstrap] Error loading game data:', err);
        setError('Something went wrong while loading game data.');
      } finally {
        setLoading(false);
      }
    };

    fetchGameData();
  }, [authLoading, isAuthenticated, applyLoginPayload]);

  // A tab left open overnight never re-runs the bootstrap above, so returning
  // to it after the player's day has ended has to record the visit itself.
  // Only on return (visible/focus), never on a timer: an unattended tab isn't
  // a visit.
  useEffect(() => {
    if (!isAuthenticated || !logicalDayEndsAt) return;

    let inFlight = false;
    let cancelled = false;

    const recordVisitIfNewDay = async () => {
      if (inFlight || document.visibilityState !== 'visible') return;
      // A waking laptop is often focused before its network is back, and a
      // failed request sends the player to the "unavailable" page.
      if (!navigator.onLine) return;
      if (Date.now() < new Date(logicalDayEndsAt).getTime()) return;

      inFlight = true;
      try {
        const payload = await recordVisit();
        if (!cancelled) applyLoginPayload(payload);
      } catch (err) {
        // Non-fatal: tried again the next time the tab is focused.
        console.error('[Bootstrap] Error recording visit:', err);
      } finally {
        inFlight = false;
      }
    };

    document.addEventListener('visibilitychange', recordVisitIfNewDay);
    window.addEventListener('focus', recordVisitIfNewDay);
    window.addEventListener('online', recordVisitIfNewDay);
    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', recordVisitIfNewDay);
      window.removeEventListener('focus', recordVisitIfNewDay);
      window.removeEventListener('online', recordVisitIfNewDay);
    };
  }, [isAuthenticated, logicalDayEndsAt, applyLoginPayload]);

  return {
    player,
    character,
    activityTimerInfo,
    populationCentreInfo,
    xpMods,
    loginState,
    loginStreak,
    loginEventAt,
    loginRewardXp,
    daysLoggedIn,
    showLoginMoment,
    markLoginMomentSeen,
    announcementUnreadCount,
    buildNumber,
    freeTimerLimitSeconds,
    gameSettings,
    onlineCount,
    loading,
    error
  };
}
