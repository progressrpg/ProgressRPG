import { expect, test, type Page } from '@playwright/test';
import { checkA11y, expectNoA11yViolations } from '../utils/a11y';
import { stabilizeTimerPage } from '../utils/authenticatedPage';
import { timerUserStorageState } from '../../playwright/testUser';

/** Makes the login moment due until the page reports it seen. */
async function makeLoginMomentDue(page: Page) {
  let seen = false;
  await stabilizeTimerPage(page);
  // Registered last, so these run instead of stabilizeTimerPage's versions.
  await page.route('**/fetch_info/', async (route) => {
    const response = await route.fetch();
    const payload = await response.json();
    await route.fulfill({
      response,
      json: {
        ...payload,
        player: { ...payload.player, onboarding_completed: true, unseen_tutorial_step_ids: [] },
        login_state: 'streak_reset',
        login_reward_xp: 0,
        days_logged_in: 23,
        show_login_moment: !seen,
      },
    });
  });
  await page.route('**/app_config/', async (route) => {
    const response = await route.fetch();
    const payload = await response.json();
    await route.fulfill({
      response,
      json: { ...payload, feature_flags: { ...payload.feature_flags, login_moment: ['all'] } },
    });
  });
  await page.route('**/me/login_moment_seen/', async (route) => {
    if (route.request().method() === 'POST') seen = true;
    await route.continue();
  });
}

test.describe('Login moment', () => {
  test.use({ storageState: timerUserStorageState('login-moment') });

  test.afterEach(async ({ page }) => {
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });

  test('fades in, shows the message, and is not repeated on reload', async ({ page }) => {
    await makeLoginMomentDue(page);
    await page.goto('/timer');

    const skip = page.getByRole('button', { name: 'Skip' });
    await expect(skip).toBeVisible();

    // No tap needed: the message opens by itself.
    const seenRequest = page.waitForResponse('**/me/login_moment_seen/');
    const message = page.getByRole('dialog', { name: 'Welcome!' });
    await expect(message).toContainText("You've shown up on 23 days.");
    await expect(skip).toBeHidden();
    await seenRequest;
    expectNoA11yViolations(await checkA11y(page));

    await page.reload();
    await expect(page.getByRole('heading', { name: 'Activity timer' })).toBeVisible();
    await expect(skip).toBeHidden();
    await expect(message).toBeHidden();
  });

  test('Skip goes straight to the message', async ({ page }) => {
    await makeLoginMomentDue(page);
    // Drop the timer that ends the fade (LOGIN_FADE_MS), so only Skip can.
    await page.addInitScript(() => {
      const realSetTimeout = window.setTimeout;
      window.setTimeout = ((handler: TimerHandler, ms?: number, ...args: unknown[]) =>
        ms === 2000 ? 0 : realSetTimeout(handler, ms, ...args)) as typeof window.setTimeout;
    });
    await page.goto('/timer');

    await page.getByRole('button', { name: 'Skip' }).click();
    await expect(page.getByRole('dialog', { name: 'Welcome!' })).toBeVisible();
  });

  test('opens without a fade when reduced motion is on', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await makeLoginMomentDue(page);
    await page.goto('/timer');

    await expect(page.getByRole('dialog', { name: 'Welcome!' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Skip' })).toBeHidden();
  });
});
