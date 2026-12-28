import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";
import { TutorialOpenContext } from "../../context/tutorialOpenContext";
import { LOGIN_FADE_MS } from "./loginFade";
import LoginMomentFade from "./LoginMomentFade";
import LoginMomentHold from "./LoginMomentHold";
import { useLoginMoment } from "./useLoginMoment";

const mockUseGame = vi.fn();
const mockUseAppConfig = vi.fn();
const mockUseFeatureFlag = vi.fn();
vi.mock("../../hooks/useGame", () => ({ useGame: () => mockUseGame() }));
vi.mock("../../hooks/useAppConfig", () => ({ useAppConfig: () => mockUseAppConfig() }));
vi.mock("../../hooks/useFeatureFlag", () => ({
  useFeatureFlag: (flag: string) => mockUseFeatureFlag(flag),
}));

const openWelcomeMessage = vi.fn();
const markLoginMomentSeen = vi.fn();

function mockGame(overrides: Record<string, unknown> = {}) {
  mockUseGame.mockReturnValue({
    player: { is_tester: true },
    showLoginMoment: true,
    markLoginMomentSeen,
    loginState: "streak_reset",
    loginStreak: 1,
    loginRewardXp: 10,
    daysLoggedIn: 23,
    ...overrides,
  });
}

function mockBrowser({ reducedMotion = false, backdropFilter = true } = {}) {
  vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: reducedMotion })));
  vi.stubGlobal("CSS", { supports: () => backdropFilter });
}

function Moment({ isFlowOpen = false }: { isFlowOpen?: boolean }) {
  const { isFading, finishFade } = useLoginMoment({ isFlowOpen, openWelcomeMessage });
  return isFading ? <LoginMomentFade onDone={finishFade} /> : null;
}

const tree = ({ tutorialOpen = false, isFlowOpen = false } = {}) => (
  <TutorialOpenContext.Provider value={tutorialOpen}>
    <Moment isFlowOpen={isFlowOpen} />
  </TutorialOpenContext.Provider>
);

const skipButton = () => screen.queryByRole("button", { name: "Skip" });

describe("login moment", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    openWelcomeMessage.mockReset();
    markLoginMomentSeen.mockReset();
    // As in the app: marking it seen is what stops it being due.
    markLoginMomentSeen.mockImplementation(() => mockGame({ showLoginMoment: false }));
    mockUseAppConfig.mockReturnValue({ isPending: false, failureCount: 0 });
    mockUseFeatureFlag.mockReturnValue(true);
    mockBrowser();
    mockGame();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("fades by itself, then opens the message and marks it seen", () => {
    const { rerender } = render(tree());
    expect(skipButton()).toBeInTheDocument();

    act(() => { vi.advanceTimersByTime(LOGIN_FADE_MS - 1); });
    expect(openWelcomeMessage).not.toHaveBeenCalled();
    expect(markLoginMomentSeen).not.toHaveBeenCalled();

    act(() => { vi.advanceTimersByTime(1); });
    expect(openWelcomeMessage).toHaveBeenCalledExactlyOnceWith({
      loginState: "streak_reset",
      loginStreak: 1,
      loginRewardXp: 10,
      daysLoggedIn: 23,
    });
    expect(markLoginMomentSeen).toHaveBeenCalledOnce();

    rerender(tree());
    expect(skipButton()).not.toBeInTheDocument();
  });

  it.each([
    ["the Skip button", () => fireEvent.click(skipButton()!)],
    ["a click anywhere", () => fireEvent.click(screen.getByRole("region", { name: "Welcome animation" }))],
    ["Escape", () => fireEvent.keyDown(document, { key: "Escape" })],
  ])("goes straight to the message, once, on %s", (_name, skip) => {
    const { rerender } = render(tree());
    act(skip);
    rerender(tree());
    act(() => { vi.advanceTimersByTime(LOGIN_FADE_MS); });
    expect(openWelcomeMessage).toHaveBeenCalledOnce();
  });

  it.each([
    ["the flag is off", () => mockUseFeatureFlag.mockReturnValue(false)],
    ["reduced motion is on", () => mockBrowser({ reducedMotion: true })],
    ["the browser can't grey the page", () => mockBrowser({ backdropFilter: false })],
  ])("opens the message without a fade when %s", (_name, arrange) => {
    arrange();
    render(tree());
    expect(skipButton()).not.toBeInTheDocument();
    expect(openWelcomeMessage).toHaveBeenCalledOnce();
    expect(markLoginMomentSeen).toHaveBeenCalledOnce();
  });

  it("does nothing once seen today", () => {
    mockGame({ showLoginMoment: false });
    render(tree());
    expect(skipButton()).not.toBeInTheDocument();
    expect(openWelcomeMessage).not.toHaveBeenCalled();
  });

  it.each([
    ["tutorial", { tutorialOpen: true }],
    ["support flow modal", { isFlowOpen: true }],
  ])("waits for the %s to close", (_name, open) => {
    const { rerender } = render(tree(open));
    act(() => { vi.advanceTimersByTime(LOGIN_FADE_MS * 2); });
    expect(skipButton()).not.toBeInTheDocument();
    expect(openWelcomeMessage).not.toHaveBeenCalled();

    rerender(tree());
    expect(skipButton()).toBeInTheDocument();
  });

  it.each([
    ["/timer", true, 1],
    ["/timer", false, 0],
    ["/library", true, 0],
  ])("while %s loads with the moment due=%s, holds the page grey: %i", (path, due, layers) => {
    mockGame({ showLoginMoment: due });
    const before = document.body.childElementCount;
    render(<MemoryRouter initialEntries={[path]}><LoginMomentHold /></MemoryRouter>);
    // RTL's own container, plus the grey layer when it is held.
    expect(document.body.childElementCount - before).toBe(1 + layers);
    expect(openWelcomeMessage).not.toHaveBeenCalled();
  });

  it("waits for the player and the server's flags, but not for flag retries", () => {
    mockGame({ player: null });
    const { rerender } = render(tree());
    expect(skipButton()).not.toBeInTheDocument();

    mockGame();
    mockUseAppConfig.mockReturnValue({ isPending: true, failureCount: 0 });
    rerender(tree());
    expect(skipButton()).not.toBeInTheDocument();
    expect(openWelcomeMessage).not.toHaveBeenCalled();

    mockUseAppConfig.mockReturnValue({ isPending: true, failureCount: 1 });
    rerender(tree());
    expect(skipButton()).toBeInTheDocument();
  });
});
