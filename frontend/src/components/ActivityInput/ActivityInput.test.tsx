import { render as rtlRender, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TamaguiProvider } from 'tamagui';

import ActivityInput from './ActivityInput';
import tamaguiConfig from '../../../tamagui.config';

// ActivityInput renders AlertDialog (#582), which needs a TamaguiProvider
// ancestor - unlike Radix's AlertDialog.Root, it isn't usable standalone.
// The app root (src/main.tsx) provides this in production; tests need
// their own.
function render(...args: Parameters<typeof rtlRender>) {
  const [ui, options] = args;
  return rtlRender(ui, {
    wrapper: ({ children }) => (
      <TamaguiProvider config={tamaguiConfig} defaultTheme="light">
        {children}
      </TamaguiProvider>
    ),
    ...options,
  });
}

const mockUseGame = vi.fn();
const mockUseSupportFlow = vi.fn();
const mockUseEntitySearchCache = vi.fn();
const mockUseFeatureFlag = vi.fn();
const openActivityReward = vi.fn();
const openSupportMode = vi.fn();
const fetchPlayerAndCharacter = vi.fn();
const fetchCharacterCurrent = vi.fn();
const fetchActivities = vi.fn();
const clearAutoStopCompletion = vi.fn();
const stop = vi.fn();
const startActivity = vi.fn();
const addEntityToCache = vi.fn();
const { playLimitReachedSound, primeAudio } = vi.hoisted(() => ({
  playLimitReachedSound: vi.fn(),
  primeAudio: vi.fn(),
}));

vi.mock('../../hooks/useGame', () => ({
  useGame: () => mockUseGame(),
}));

vi.mock('../LoginMoment/useLoginMoment', () => ({
  useLoginMoment: () => ({ isFading: false, finishFade: vi.fn() }),
}));

vi.mock('../../hooks/useSupportFlow', () => ({
  useSupportFlow: (...args) => mockUseSupportFlow(...args),
}));

vi.mock('../../hooks/useEntitySearchCache', () => ({
  useEntitySearchCache: (...args) => mockUseEntitySearchCache(...args),
}));

vi.mock('../../hooks/useFeatureFlag', () => ({
  useFeatureFlag: (flag: string) => mockUseFeatureFlag(flag),
}));

vi.mock('../SupportFlow/SupportFlowModal', () => ({
  default: () => null,
}));

vi.mock('../../utils/sounds', () => ({
  playLimitReachedSound,
  primeAudio,
}));

vi.mock('@tanstack/react-query', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@tanstack/react-query')>();
  return {
    ...actual,
    useQueryClient: () => ({ invalidateQueries: vi.fn() }),
  };
});

describe('ActivityInput', () => {
  beforeEach(() => {
    mockUseSupportFlow.mockReset();
    openActivityReward.mockReset();
    openSupportMode.mockReset();
    fetchPlayerAndCharacter.mockReset();
    fetchCharacterCurrent.mockReset();
    fetchActivities.mockReset();
    clearAutoStopCompletion.mockReset();
    stop.mockReset();
    startActivity.mockReset();
    addEntityToCache.mockReset();
    playLimitReachedSound.mockReset();
    mockUseFeatureFlag.mockReset().mockReturnValue(false);

    fetchPlayerAndCharacter.mockResolvedValue(null);
    fetchCharacterCurrent.mockResolvedValue(null);
    fetchActivities.mockResolvedValue(null);

    mockUseSupportFlow.mockReturnValue({
      openWelcomeMessage: vi.fn(),
      openActivityReward,
      openSupportMode,
      flowState: { isOpen: false },
      flowDispatch: vi.fn(),
      handleConfirmActivity: vi.fn(),
    });

    mockUseEntitySearchCache.mockReturnValue({
      entities: [],
      addEntityToCache,
    });

    mockUseGame.mockReturnValue({
      activityTimer: {
        currentActivity: null,
        status: 'empty',
        stop,
        startActivity,
        elapsed: 0,
        limitSeconds: null,
        limitReached: false,
        autoStopCompletion: {
          xpGained: 12,
          baseXp: 6,
          xpMultiplier: 2,
          levelUps: [3],
          stopReason: 'free_limit',
          activityName: 'Write docs',
          elapsedSeconds: 15,
        },
        clearAutoStopCompletion,
      },
      fetchPlayerAndCharacter,
      fetchCharacterCurrent,
      fetchActivities,
      loginState: 'none',
      loginStreak: 0,
      loginEventAt: null,
      player: { is_premium: false },
      freeTimerLimitSeconds: 15,
    });
  });

  it('opens the activity reward flow after an auto-stop completion', async () => {
    render(<ActivityInput />);

    await waitFor(() => {
      expect(fetchPlayerAndCharacter).toHaveBeenCalledTimes(1);
      expect(fetchCharacterCurrent).toHaveBeenCalledTimes(1);
      expect(fetchActivities).toHaveBeenCalledTimes(1);
      expect(openActivityReward).toHaveBeenCalledWith({
        xpGained: 12,
        baseXp: 6,
        xpMultiplier: 2,
        levelUps: [3],
        isAutoStopped: true,
        showUpgradePrompt: true,
        activityName: 'Write docs',
        elapsedSeconds: 15,
      });
      expect(playLimitReachedSound).toHaveBeenCalledTimes(1);
      expect(clearAutoStopCompletion).toHaveBeenCalledTimes(1);
    });
  });

  it('refreshes player data after a manual stop so the infobar updates xp', async () => {
    const user = userEvent.setup();
    stop.mockResolvedValue({ xp_gained: 16, base_xp: 16, xp_multiplier: 1, level_ups: [2], duration_seconds: 16 });

    mockUseGame.mockReturnValue({
      activityTimer: {
        currentActivity: { name: 'Write docs' },
        status: 'active',
        stop,
        startActivity,
        elapsed: 15,
        limitSeconds: 15,
        limitReached: false,
        autoStopCompletion: null,
        clearAutoStopCompletion,
      },
      fetchPlayerAndCharacter,
      fetchCharacterCurrent,
      fetchActivities,
      loginState: 'none',
      loginStreak: 0,
      loginEventAt: null,
      player: { is_premium: false },
      freeTimerLimitSeconds: 15,
    });

    render(<ActivityInput />);

    await user.click(screen.getByRole('button', { name: 'Stop' }));

    await waitFor(() => {
      expect(stop).toHaveBeenCalledWith({ activityName: 'Write docs' });
      expect(fetchPlayerAndCharacter).toHaveBeenCalledTimes(1);
      expect(fetchCharacterCurrent).toHaveBeenCalledTimes(1);
      expect(fetchActivities).toHaveBeenCalledTimes(1);
      expect(openActivityReward).toHaveBeenCalledWith({
        xpGained: 16,
        baseXp: 16,
        xpMultiplier: 1,
        taskXpMultiplier: null,
        levelUps: [2],
        isAutoStopped: false,
        showUpgradePrompt: true,
        activityName: 'Write docs',
        elapsedSeconds: 16,
        taskId: null,
      });
      expect(playLimitReachedSound).toHaveBeenCalledTimes(1);
    });
  });

  it('does not show free-limit upgrade prompt for non-free auto-stop reasons', async () => {
    mockUseGame.mockReturnValue({
      activityTimer: {
        currentActivity: null,
        status: 'empty',
        stop,
        startActivity,
        elapsed: 0,
        limitSeconds: null,
        limitReached: false,
        autoStopCompletion: {
          xpGained: 12,
          baseXp: 6,
          xpMultiplier: 2,
          levelUps: [3],
          stopReason: 'preset_limit',
          activityName: 'Write docs',
          elapsedSeconds: 15,
        },
        clearAutoStopCompletion,
      },
      fetchPlayerAndCharacter,
      fetchCharacterCurrent,
      fetchActivities,
      loginState: 'none',
      loginStreak: 0,
      loginEventAt: null,
      player: { is_premium: false },
      freeTimerLimitSeconds: 15,
    });

    render(<ActivityInput />);

    await waitFor(() => {
      expect(openActivityReward).toHaveBeenCalledWith({
        xpGained: 12,
        baseXp: 6,
        xpMultiplier: 2,
        levelUps: [3],
        isAutoStopped: true,
        showUpgradePrompt: false,
        activityName: 'Write docs',
        elapsedSeconds: 15,
      });
    });
  });

  it('shows an auto-stop warning after 90 percent of a limited timer has elapsed', () => {
    mockUseGame.mockReturnValue({
      activityTimer: {
        currentActivity: { name: 'Write docs' },
        status: 'active',
        stop,
        startActivity,
        elapsed: 27,
        limitSeconds: 30,
        limitReached: false,
        autoStopCompletion: null,
        clearAutoStopCompletion,
      },
      fetchPlayerAndCharacter,
      fetchCharacterCurrent,
      fetchActivities,
      loginState: 'none',
      loginStreak: 0,
      loginEventAt: null,
      player: { is_premium: false },
      freeTimerLimitSeconds: 30,
    });

    render(<ActivityInput />);

    expect(
      screen.getByText('This timer will stop automatically when it reaches 0:30.')
    ).toBeInTheDocument();
  });

  it('does not show the auto-stop warning before 90 percent of the limit', () => {
    mockUseGame.mockReturnValue({
      activityTimer: {
        currentActivity: { name: 'Write docs' },
        status: 'active',
        stop,
        startActivity,
        elapsed: 26,
        limitSeconds: 30,
        limitReached: false,
        autoStopCompletion: null,
        clearAutoStopCompletion,
      },
      fetchPlayerAndCharacter,
      fetchCharacterCurrent,
      fetchActivities,
      loginState: 'none',
      loginStreak: 0,
      loginEventAt: null,
      player: { is_premium: false },
      freeTimerLimitSeconds: 30,
    });

    render(<ActivityInput />);

    expect(
      screen.queryByText('This timer will stop automatically when it reaches 0:30.')
    ).not.toBeInTheDocument();
  });

  it('does not submit the timer or open Task Support when the user cancels', async () => {
    const user = userEvent.setup();

    mockUseGame.mockReturnValue({
      activityTimer: {
        currentActivity: { name: 'Write docs' },
        status: 'active',
        stop,
        startActivity,
        elapsed: 10,
        limitSeconds: 30,
        limitReached: false,
        autoStopCompletion: null,
        clearAutoStopCompletion,
      },
      fetchPlayerAndCharacter,
      fetchCharacterCurrent,
      fetchActivities,
      loginState: 'none',
      loginStreak: 0,
      loginEventAt: null,
      player: { is_premium: false },
      freeTimerLimitSeconds: 30,
    });

    render(<ActivityInput />);

    await user.click(screen.getByRole('button', { name: 'Open support mode' }));

    expect(screen.getByRole('alertdialog')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(stop).not.toHaveBeenCalled();
    expect(openSupportMode).not.toHaveBeenCalled();
  });

  it('submits the active timer and opens Task Support when confirmed', async () => {
    const user = userEvent.setup();
    stop.mockResolvedValue(null);

    mockUseGame.mockReturnValue({
      activityTimer: {
        currentActivity: { name: 'Write docs' },
        status: 'active',
        stop,
        startActivity,
        elapsed: 10,
        limitSeconds: 30,
        limitReached: false,
        autoStopCompletion: null,
        clearAutoStopCompletion,
      },
      fetchPlayerAndCharacter,
      fetchCharacterCurrent,
      fetchActivities,
      loginState: 'none',
      loginStreak: 0,
      loginEventAt: null,
      player: { is_premium: false },
      freeTimerLimitSeconds: 30,
    });

    render(<ActivityInput />);

    await user.click(screen.getByRole('button', { name: 'Open support mode' }));

    expect(screen.getByRole('alertdialog')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Submit & continue' }));

    await waitFor(() => {
      expect(stop).toHaveBeenCalledWith({ activityName: 'Write docs' });
      expect(fetchPlayerAndCharacter).toHaveBeenCalledTimes(1);
      expect(fetchCharacterCurrent).toHaveBeenCalledTimes(1);
      expect(fetchActivities).toHaveBeenCalledTimes(1);
      expect(openSupportMode).toHaveBeenCalledTimes(1);
    });
  });
});
