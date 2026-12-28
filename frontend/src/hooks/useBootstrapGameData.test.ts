import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useBootstrapGameData } from "./useBootstrapGameData";

const mockUseAuth = vi.fn();
const mockApiFetch = vi.fn();

vi.mock("../context/AuthContext", () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock("../utils/api", () => ({
  apiFetch: (...args: unknown[]) => mockApiFetch(...args),
}));

describe("useBootstrapGameData", () => {
  beforeEach(() => {
    mockUseAuth.mockReset();
    mockApiFetch.mockReset();
  });

  it("stays loading while auth is still resolving, without fetching", () => {
    mockUseAuth.mockReturnValue({ isAuthenticated: false, loading: true });

    const { result } = renderHook(() => useBootstrapGameData());

    expect(result.current.loading).toBe(true);
    expect(mockApiFetch).not.toHaveBeenCalled();
  });

  it("resets to logged-out defaults when not authenticated", async () => {
    mockUseAuth.mockReturnValue({ isAuthenticated: false, loading: false });

    const { result } = renderHook(() => useBootstrapGameData());

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.loginState).toBe("none");
    expect(result.current.loginStreak).toBe(0);
    expect(result.current.loginEventAt).toBeNull();
    expect(result.current.loginRewardXp).toBe(0);
    expect(mockApiFetch).not.toHaveBeenCalled();
  });

  it("populates game data from /fetch_info/ when authenticated", async () => {
    mockUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
    mockApiFetch.mockResolvedValue({
      player: { id: 1 },
      character: { id: 2 },
      activity_timer: { id: 3 },
      population_centre: { id: 4 },
      xp_mods: [{ id: 5 }],
      login_state: "streak",
      login_streak: "7",
      login_event_at: "2026-01-01T00:00:00Z",
      login_reward_xp: "50",
      announcement_unread_count: "2",
      build_number: "abc123",
      game_settings: { free_timer_limit_seconds: 900 },
      online_count: "12",
    });

    const { result } = renderHook(() => useBootstrapGameData());

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(mockApiFetch).toHaveBeenCalledWith("/fetch_info/");
    expect(result.current.player).toEqual({ id: 1 });
    expect(result.current.character).toEqual({ id: 2 });
    expect(result.current.loginState).toBe("streak");
    expect(result.current.loginStreak).toBe(7);
    expect(result.current.loginRewardXp).toBe(50);
    expect(result.current.announcementUnreadCount).toBe(2);
    expect(result.current.onlineCount).toBe(12);
    expect(result.current.freeTimerLimitSeconds).toBe(900);
    expect(result.current.error).toBeNull();
  });

  it("falls back to the top-level free timer limit when game_settings omits it", async () => {
    mockUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
    mockApiFetch.mockResolvedValue({
      player: null,
      character: null,
      activity_timer: null,
      population_centre: null,
      free_timer_limit_seconds: 600,
    });

    const { result } = renderHook(() => useBootstrapGameData());

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.freeTimerLimitSeconds).toBe(600);
  });

  it("uses the default free timer limit when neither source provides one", async () => {
    mockUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
    mockApiFetch.mockResolvedValue({ player: null, character: null, activity_timer: null, population_centre: null });

    const { result } = renderHook(() => useBootstrapGameData());

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.freeTimerLimitSeconds).toBe(1800);
  });

  it("sets an error and stops loading when the fetch fails", async () => {
    mockUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
    mockApiFetch.mockRejectedValue(new Error("network down"));

    const { result } = renderHook(() => useBootstrapGameData());

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.error).toBe("Something went wrong while loading game data.");
  });

  it("marks the login moment seen locally even if telling the server fails", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    mockUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
    mockApiFetch.mockImplementation((path: string) =>
      path === "/me/login_moment_seen/"
        ? Promise.reject(new Error("nope"))
        : Promise.resolve({ player: null, days_logged_in: 23, show_login_moment: true })
    );
    const { result } = renderHook(() => useBootstrapGameData());
    await waitFor(() => expect(result.current.showLoginMoment).toBe(true));
    expect(result.current.daysLoggedIn).toBe(23);

    await act(async () => { result.current.markLoginMomentSeen(); });

    expect(result.current.showLoginMoment).toBe(false);
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/me/login_moment_seen/",
      expect.objectContaining({ method: "POST" })
    );
    consoleError.mockRestore();
  });

  describe("when the tab is still open after the player's day ends", () => {
    const loginFields = (dayEndsAt: string) => ({
      login_state: "streak_continues",
      login_streak: 3,
      login_event_at: "2026-01-01T09:00:00Z",
      login_reward_xp: 14,
      logical_day_ends_at: dayEndsAt,
    });
    const PAST = new Date(Date.now() - 60_000).toISOString();
    const FUTURE = new Date(Date.now() + 86_400_000).toISOString();

    const visitCalls = () =>
      mockApiFetch.mock.calls.filter(([path]) => path === "/me/record_visit/");

    async function renderLoaded(dayEndsAt: string, visit: () => Promise<unknown>) {
      mockUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
      mockApiFetch.mockImplementation((path: string) =>
        path === "/me/record_visit/"
          ? visit()
          : Promise.resolve({ player: null, ...loginFields(dayEndsAt) })
      );
      const { result } = renderHook(() => useBootstrapGameData());
      await waitFor(() => expect(result.current.loading).toBe(false));
      return result;
    }

    const focusTab = () => act(async () => { window.dispatchEvent(new Event("focus")); });

    afterEach(() => {
      vi.restoreAllMocks();
    });

    it("records the visit on return, once, without going back to loading", async () => {
      const result = await renderLoaded(PAST, () =>
        Promise.resolve({
          ...loginFields(FUTURE),
          login_streak: 4,
          login_event_at: "2026-01-02T09:00:00Z",
        })
      );
      expect(visitCalls()).toHaveLength(0);

      await focusTab();

      expect(result.current.loginStreak).toBe(4);
      expect(result.current.loginEventAt).toBe("2026-01-02T09:00:00Z");
      expect(result.current.loading).toBe(false);

      await focusTab();
      expect(visitCalls()).toHaveLength(1);
    });

    it("does nothing while the same day is still running", async () => {
      await renderLoaded(FUTURE, () => Promise.resolve(loginFields(FUTURE)));
      await focusTab();
      expect(visitCalls()).toHaveLength(0);
    });

    it("ignores a hidden or offline tab", async () => {
      await renderLoaded(PAST, () => Promise.resolve(loginFields(FUTURE)));

      const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      await focusTab();
      visibility.mockReturnValue("visible");

      const online = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
      await focusTab();
      expect(visitCalls()).toHaveLength(0);

      online.mockReturnValue(true);
      await act(async () => { window.dispatchEvent(new Event("online")); });
      expect(visitCalls()).toHaveLength(1);
    });

    it("keeps the current state and retries on the next focus if it fails", async () => {
      vi.spyOn(console, "error").mockImplementation(() => {});
      const result = await renderLoaded(PAST, () => Promise.reject(new Error("nope")));

      await focusTab();
      expect(result.current.loginStreak).toBe(3);
      expect(result.current.error).toBeNull();

      await focusTab();
      expect(visitCalls()).toHaveLength(2);
    });
  });
});
