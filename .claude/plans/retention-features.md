# Plan: Retention features (login moment, reminders, streak badges)

Planning only. No application code changes on this branch. Follows `planning-template.md`, with data model, API, frontend, tests, risks and tasks broken out per phase.

Related issues: #809 (welcome modal once per day, **open**, delivered by Phase 1), #602 (replace Web Audio synthesis with assets, **open**, overlaps Phase 5), #816 and #817 (preferences and the 7-day inactivity email, shipped).

**Goal:** give people reasons to come back even on days when they complete nothing. The audience has executive dysfunction, so showing up is the win, and nothing may imply they failed.

---

## 1. Summary

| Phase | What ships | Depends on |
|---|---|---|
| 0. Count every visit | Opening the app counts as a login, not only typing a password | nothing |
| 1. Login moment | The whole page fades from grey to colour, once a day, by itself, skippable. No sound for now | 0 |
| 2. Reminder emails | On by default, user-set time and frequency, auto-pause, click measurement | 0 |
| 3. Streak badges and bonuses | "Best streak" badge in the existing achievements, plus milestone XP | 0 |
| 4. Streak rewards (later) | Free week or discount | 3 |
| 5. Sound (later) | Charging sound, saved sound setting, background media player | #602 |

### Decisions from review
- Opening the app counts as a login for streaks and daily XP.
- Past timer activity fills in missing login days, once, with no XP.
- The login moment changes only the **existing page's colours**, from greyscale to normal. No new scene or artwork.
- The login moment plays by itself, with no tap. The charging sound **and its on/off setting** move to Phase 5.
- Daily login XP stays as it is, including the return to base XP after a break. Bonuses for **reaching** streak milestones are added instead (Phase 3). Repairing a broken streak is out of scope.
- The first login of the day always triggers the login moment, even with a timer running. It can be skipped but not turned off.
- Reminders are **on by default**. They resume after a pause when the person returns, and pause without a final email.
- Weekly reminders have a chosen weekday. Reminders come from Duncan, with replies going to support. No holdout at launch. Send and click records are kept for 12 months.
- Badges: add "Best streak" and "Days shown up"; remove "Player level".

**Phase 0 was not in the brief, but everything else depends on it.** The app currently records a login only when someone submits their password. "Remember me" sessions last 30 days, so someone who opens the app every day can have a broken streak, get no login moment, and be emailed on days they were here.

**Approach:** extend what exists (`UserLogin`, `day_boundaries`, `ACHIEVEMENT_DEFINITIONS`, dynamic preferences, `SupportFlowModal`, Celery Beat scans). The only new models are two for reminders.

---

## 2. What already exists

Findings come from reading the code; nothing was run.

### Logins and streaks
- `UserLogin` rows are created in two places: `CustomTokenObtainPairSerializer.validate` (password login) and the `user_logged_in` signal. **Token refresh, `/fetch_info/` and the email-confirmation sign-in create none.**
- **Stale state bug.** `get_login_state` describes the *latest login row*, not today. If the last password login was three days ago, a remembered user can be told `streak_continues` with a streak of 0.
- The first login of each day awards 10-20 XP through a `post_save` signal on `UserLogin`.
- `UserLogin.days_logged_in` and `max_login_streak` already exist, so "total days" and "best streak" need no new queries.

### Welcome modal
- `useWelcomeMessageEffect` dedupes with `sessionStorage`, so every new tab can show it again (#809).
- "Your login streak has been reset" exists in **two** places: `login_services.update_login_streak` and `WelcomeMessageScreen.tsx`. The backend string is never displayed: its only caller discards it.
- It opens only on `/timer`, where `useActivityInput` is mounted. `/` redirects signed-in users there.

### Sound and motion
- `sounds.ts` synthesises tones. There is no mute setting.
- `playChime` waits for `ctx.resume()` before playing. With no user gesture, a sound requested on page load is not dropped: it can play **at the user's next click**.
- `_a11y.scss` neutralises CSS animation for reduced motion. It does **not** affect `framer-motion`, which is already installed and provides `useReducedMotion`.

### Email
- `inactivity_reminder_service` runs daily at 09:00 UTC and emails anyone at *exactly* 7 logical days of inactivity. It keeps no send record. It is off until `GameSettings.inactivity_reminders_enabled_from` is set.
- Its copy, "We miss you", breaks the no-guilt rule.
- **No email has an unsubscribe link.**
- `send_email_to_users` cannot set headers. `_send_email_message` can, which `List-Unsubscribe` needs.
- #817 rejected repeated reminders as conflicting with the "no individual pressure" principle. Turning reminders on by default reverses that decision, so the default frequency, tone and easy opt-out matter more (section 6, "On by default").

### Settings and time
- `/me/preferences/` exposes **booleans only**. A new boolean appears on the Preferences tab with no extra API work.
- `progression/day_boundaries.py` is the single definition of a day: the user's time zone plus `day_start_time` (default 02:00).
- `CustomUser.timezone` defaults to UTC. Registration sends the browser's zone, but older accounts may still be on UTC.
- Celery runs in UTC. `CELERY_TIMEZONE = "Europe/London"` in `celery.py` is a plain module variable and has no effect.

### Analytics
- `RouteChangeTracker` sends `pathname + search` to Google Analytics, so a tracking key in a URL would leak there unless it is stripped first.

---

## 3. Answers to "check and propose"

### 3.1 Reminders and the 7-day inactivity email
**Proposal: retire the 7-day email when reminders launch.** `send_due_reminders()` does nothing while the global reminder switch is on, so nobody can get both.

With reminders on by default, the only people left for the 7-day email would be those who **turned reminders off**. Emailing them anyway would ignore their choice.

| User | Scheduled reminders | 7-day email |
|---|---|---|
| Reminders on | Yes | No |
| Reminders auto-paused | No | No |
| Reminders turned off or unsubscribed | No | No |
| Has not visited since launch | No | No |
| Global reminder switch off | No | Yes, as today |

- Hide the old preference while reminders are live. When creating a schedule, **carry over an existing opt-out**: anyone who turned the 7-day email off starts with reminders off.
- Delete the old service in a later clean-up, once reminders have proved stable.

### 3.2 Scheduling for per-user times and time zones
**Proposal: store `next_send_at` (UTC, indexed) per user and scan for due rows every 5 minutes.**

- Compute it from local wall-clock time each time, never by adding 24 hours, so daylight-saving changes do not shift it.
- Recompute when the user changes frequency, send time, time zone or `day_start_time`.
- If a slot is more than 3 hours late (worker outage), skip to the next one rather than sending at an odd hour.
- *Alternative: one delayed Celery task per user.* Rejected for the reason in the waitlist nudge plan: production Redis uses `allkeys-lru` and can evict long-held tasks.
- *Alternative: compute every user's local time on every scan.* Simpler schema, but it reads every user 288 times a day on a worker with concurrency 1.

### 3.3 Do streaks and reminders define "a day" the same way?
**They will if reminders use `logical_date_for`. Four details matter:**

1. **Missing visits.** Both would be wrong for remembered sessions until Phase 0 ships.
2. **Reminder times before the day starts.** With a 02:00 day start, a 01:00 reminder belongs to the *previous* day. The skip check must use the logical day containing the send slot, not the calendar date.
3. **Setting changes.** Login rows keep the date stamped at the time, while the inactivity service recalculates from timestamps. Reminders should read the stamped `logical_date`. A time zone change can blur one day, which is acceptable.
4. **Metrics differ.** `track_user_session` uses UTC dates. Do not build reminder reporting on `DailyEngagementSnapshot`.

#809 says "calendar day". Implement it as the logical day.

### 3.4 People who log in without an email prompt
**Proposal: treat them exactly the same in the product, skip that day's email, and separate them only in reporting.**

- Same login moment, XP, streak and badges. Nothing suggests an email was expected.
- A visit resets the auto-pause clock, whether or not it came from an email.
- Do not change their schedule automatically. They chose it, and silent changes are confusing.

Each user-day falls into one reporting group, derived from existing rows:

| Group | Rule |
|---|---|
| Clicked | Reminder clicked that logical day |
| Returned without clicking | Reminder sent, then first visit later that day, no click |
| Unprompted | Visited with no reminder sent beforehand that day |
| Did not return | Reminder sent, no visit that day |

**Limit:** this shows correlation, not cause. Reminders go only to people who have not yet visited that day, so comparing "reminded" with "unprompted" is biased. Comparing copy variants is fair because they are assigned at random. Proving that reminders work needs a holdout, which was ruled out for launch.

---

## 4. Phase 0: Count every visit

### Data model and migrations
- `UserLogin.source`: `password`, `visit` or `backfill`. Give it a **database-level default** (`db_default`). Migrations run before the old web process is replaced, so a plain NOT NULL column would break logins during the deploy.
- One-off backfill: add `backfill` rows for days with a **timer** activity but no login. Exclude `manual` activities, which can be logged for days the user was not here.

### API
- New `record_daily_visit(user)` in `login_services.py`: if no login exists for the current logical day, create one with `source=visit`. The existing signal then awards the daily XP.
- `FetchInfoAPIView` calls it **before** `get_login_state`. That also fixes the stale state, because the latest login is then always today's.
- **Lock the user row** while checking and creating. Two tabs opening together would otherwise both count as first and award XP twice.
- `POST /me/record_visit/` for tabs left open overnight. It calls the same function and returns the login fields only.

### Frontend
- `fetch_info` also returns `logical_day_ends_at`. When a tab becomes visible after that time, call `record_visit`.
- Do not re-run the full bootstrap for this: it sets the global loading state and reloads the timer.

### Tests
- A remembered session with no password login gets one login row per logical day.
- Repeat and concurrent calls create one row and award XP once.
- Visits either side of `day_start_time` land on the right days.
- A password login followed by `fetch_info` creates no second row.
- An email-confirmation sign-in gets day 1 of its streak.
- Backfill awards no XP and never lowers a streak.

### Risks
- **Economy:** remembered users start receiving daily login XP. Intended, but worth a release note.
- **Do not hook into token refresh.** Access tokens last 5 minutes and background tabs poll, so an unattended tab would count as a visit.
- **Backfill:** use `bulk_create` so the XP signal does not fire. `timestamp` is `auto_now_add`, so set it with a follow-up update.

### Tasks
1. ✅ **0.1** Add `UserLogin.source`, `record_daily_visit`, and the call in `fetch_info`.
2. ✅ **0.2** Add `record_visit` and the open-tab day rollover.
3. ✅ **0.3** Backfill migration. It skips the player's current day, so their next visit still earns XP.

---

## 5. Phase 1: Login moment

### Experience
1. On the first visit of the day, `/timer` loads in greyscale.
2. The page fades to its normal colours over about 2 seconds, by itself.
3. The existing welcome modal then opens with the message, today's XP, and the "Start" and "Get support" buttons. If a timer is already running or paused, show "Continue" instead.
4. A "Skip" button, a click anywhere or Escape ends the fade and goes straight to the message.

### Copy

| State | Message direction |
|---|---|
| First ever | "Welcome to Progress RPG. Let's get started!" |
| Streak continues | "That's 4 days in a row." |
| Streak broken | "You've shown up on 23 days." No mention of a streak, gap or reset |
| Fallback | "Welcome back! You showed up today." |

### Data model and migrations
- `Player.login_moment_seen_on`: nullable date (logical day).
- *Alternative:* `localStorage`, as #809 suggests. Rejected because phone and laptop would each show it.

### API
- `fetch_info` and `record_visit` add `days_logged_in` and `show_login_moment`.
- `POST /me/login_moment_seen/` sets today's logical date. Call it when the **message** opens: a reload after that does not repeat it, and closing the page mid-fade does not lose the message.
- Keep the internal `streak_reset` value: users never see it, and renaming it would couple the separate frontend and backend deploys.
- Delete the unused backend message function rather than rewording it.

### Frontend
- Keep the existing `WELCOME_MESSAGE` screen and modal at their current size. Add one small component for the fade, which opens the modal when it ends. Returning from the support menu does not replay it.
- Gate on `show_login_moment` and remove the `sessionStorage` key.
- If the tutorial is open (new users, unseen steps), wait and show the moment when it closes.
- **Animation:** place a fixed overlay with `backdrop-filter: grayscale(1)` over the page and fade its opacity to 0, then remove it.
- *Alternative:* `filter: grayscale()` on the app container. Rejected, because a filter on a parent changes how `position: fixed` children are placed, which could shift the page layout.
- Show the overlay from the first paint of the page, including while the timer page's code loads (`LoginMomentHold`), so it does not flash colour, then grey, then colour.
- Browsers without `backdrop-filter` skip the fade and show the message.
- **Reduced motion:** use `useReducedMotion`. Skip the fade and open the message with the page already in colour.
- Put the fade behind a `login_moment` feature flag, testers first. Copy and once-a-day fixes ship to everyone.

### Tests
- Backend: shown once per logical day across devices; correct after a day rollover; `days_logged_in` returned.
- Vitest: each message state; no "reset", "lost" or "missed" wording; Skip and Escape; reduced-motion path; plays without a tap; waits for the tutorial.
- Playwright: one spec for show, skip, reload, not shown again. One axe check on the open moment.
- Existing tests to update: welcome-message cases in `SupportFlowModal`, `useActivityInput`, `ActivityInput` and `UnifiedTimerHome`, plus the bootstrap mocks.

### Risks
- **Too subtle:** if the page has little colour, the fade may be hard to notice. Check early with testers.
- **Performance:** a full-page `backdrop-filter` can stutter on low-end phones. Test on one, and shorten the fade if needed.
- **It becomes a chore:** keep it to about 2 seconds, and never delay the message after Skip.
- **Sensory load:** no flashing, and gentle colour changes, since it plays without being asked.

### Tasks
1. ✅ **1.1** Replace the streak-reset copy, add `days_logged_in`, delete the unused backend messages.
2. ✅ **1.2** Server-driven once-a-day gate (closes #809).
3. ✅ **1.3** Greyscale-to-colour fade, skip and reduced motion, behind the flag.
4. **1.4** Tester feedback, then enable for all.

---

## 6. Phase 2: Reminder emails

### Data model and migrations

**`ReminderSchedule`** (one per user, created on their first visit after launch)

| Field | Purpose |
|---|---|
| `enabled` | On by default, unless they had turned off the 7-day email |
| `interval_days` | 1, 2, 3 or 7. Default 3 (question 21) |
| `weekday` | Weekly only. Defaults to the day it was chosen |
| `send_time` | Local wall-clock time, default 09:00 |
| `next_send_at` | UTC, indexed, null when off or paused |
| `paused_at` | Set by auto-pause |
| `notice_seen_at` | Nothing is sent until the user has seen the notice |
| `engaged_from` | Date the notice was seen, or reminders were enabled or resumed, so the pause clock starts fresh |

**`ReminderEmail`** (one per email)

| Field | Purpose |
|---|---|
| `user`, `logical_date` | Unique together: at most one reminder per day |
| `key` | Random, unique, from `secrets.token_urlsafe(32)` |
| `subject_variant`, `body_variant` | Stable copy IDs |
| `sent_at` | Set after the mail server accepts it |
| `clicked_at` | First click only |

**Other fields**
- `GameSettings.reminder_emails_rollout` (off, testers or everyone; default off, so testers can go first) and `reminder_pause_after_days` (default 14). Add both to the admin `fieldsets`; the existing inactivity field was missed there at first.
- `CustomUser.email_unsubscribe_token`: nullable, unique, created when first needed. Separate from the click key, so old unsubscribe links survive pruning of reminder rows, and the inactivity email can use it too.

*Alternative:* store schedule fields as dynamic preferences. Rejected, because the scan needs an indexed query and that API handles only booleans.

### On by default
- **Create schedules on visits, not by migration.** `record_daily_visit` creates the row. A bulk migration would start emailing every dormant account for two weeks, which risks spam complaints and harms delivery of all other email.
- **Tell people first.** The finished login moment shows one notice: "We'll send a gentle reminder every few days at 9am. Change or turn off." Store `notice_seen_at` on the schedule, and send nothing until it is set.
- **Time zone:** the notice names the zone in use. If the browser's zone differs, offer to switch. This matters most for older accounts still on UTC.
- **Only email confirmed addresses** (`is_confirmed`).
- **Consent:** default-on email may need a different legal basis from opt-in. Question 11 must be answered **before launch**.

### How a send works
1. Every 5 minutes, select due rows with `select_for_update(skip_locked=True)`, matching the waitlist service. This prevents overlapping scans from claiming the same row.
2. Work out the slot's logical day, then, in order:
   - More than 3 hours late: skip.
   - Account inactive, unconfirmed or pending deletion, or notice not yet seen: skip.
   - Already visited that logical day: skip.
   - Quiet for `reminder_pause_after_days` or more: pause and stop.
   - Otherwise: create the `ReminderEmail` and queue the send after commit.
3. Set `next_send_at` to the next slot in every case except a pause.
4. The send task takes only the reminder ID, so no address sits in Redis. It **re-checks** for a visit, opt-out or stale slot, sends, then sets `sent_at`. If `sent_at` is already set, it does nothing.

**Auto-pause:** quiet days are counted from the latest of last visit, last click and `engaged_from`. The next visit resumes reminders automatically. No email announces the pause.

**Delivery guarantee:** if the worker dies between sending and saving `sent_at`, a retry could send twice. This is rare and accepted.

### Copy rotation
- Keep subjects and bodies in one Python file with permanent IDs. **Changed wording gets a new ID**, or results mix.
- Pick each at random, excluding the one that user received last. A fixed order would confuse variant with timing.
- Use one shared `.txt` and `.html` template for layout. Sign as Duncan, and set `Reply-To` to the support address, since the sender is a no-reply address.
- Start with about 4 subjects and 4 bodies. More would spread a small user base too thinly to compare.
- Tone examples: "Your village is here when you want it", "One tiny thing, if you fancy it". Never "we miss you", streak counts, or days since the last visit.

### Links and click recording
- Link: `FRONTEND_URL/?r=<key>`, which already redirects signed-in users to `/timer`.
- On startup, before Google Analytics and the router load, read `r`, hold it in memory and **remove it from the URL**. This prevents the leak to analytics and survives the redirect to login.
- Record the click once the page has loaded, is visible, and either 2 seconds have passed or the user has interacted. Simple link scanners never run the script. Some scanners run a full browser, so treat clicks as approximate.
- The key only marks its own row as clicked. It is never exchanged for a session.

### API

| Endpoint | Auth | Notes |
|---|---|---|
| `GET/PATCH /me/reminder_settings/` | User | Recomputes `next_send_at`. PATCH returns `503` when globally off, per `CLAUDE.md` |
| `POST /reminders/click/` | None | Always `204`, so it reveals nothing about valid keys |
| `POST /reminders/unsubscribe/` | Token | Used by the confirmation page. Always `204` |
| `POST /reminders/unsubscribe/<token>/` | Token | For the mail client's one-click button |

- Click and unsubscribe must keep working when reminders are globally off.
- Add `List-Unsubscribe` and `List-Unsubscribe-Post` headers. They need the public **API** address, so `PUBLIC_API_URL` must be set on the Celery worker. Without it the one-click button is left out.
- Email unsubscribe turns off reminders **and** the inactivity email.
- Changing `timezone` through `/me/user_settings/` also recomputes `next_send_at`. `day_start_time` does not affect it: slots are calendar dates and times, and the logical day is worked out when each comes due.
- `POST /me/reminder_notice_seen/` starts the schedule. Reminders count from the last visit or settings change, so the first arrives `interval_days` later.

### Frontend
- "Reminders" section on the Preferences tab: on/off, frequency, time, the time zone in use, and next send time. No resume button: opening the app already ends a pause, so nobody can see one.
- For weekly reminders, show a weekday picker.
- `/unsubscribe/:token` page with one **button**. Never unsubscribe on page load, because scanners open links.
- The one-off notice described in "On by default", with "Change" and "Turn off" actions.

### Changes to the existing inactivity email
- Stop sending while reminders are live (3.1). The other fixes still matter until then.
- Add the unsubscribe link and headers.
- Replace "We miss you" and "in case you'd forgotten" with neutral copy.

### Privacy
- Add reminders and click measurement to the privacy policy, in both `docs/legal/privacy-policy.md` and `PrivacyPolicyPage.tsx`.
- `perform_account_wipe` keeps the user row, so it must explicitly delete both reminder tables' rows and clear the unsubscribe token.
- Include reminder settings and history in the user data download.
- Prune reminder records after 12 months.
- Keep offers out of reminders. Promotional content may change the legal basis (question 11).

### Tests
- **Next slot:** time zones, both daylight-saving changes, send times before `day_start_time`, setting changes, no second email on a day already emailed.
- **Scan:** each skip rule, late slot, pause at exactly x days, resume on visit, fresh clock on enabling, global switch off, overlapping scans.
- **Send task:** visit between queueing and sending, retry after success, headers present, key not derived from user data.
- **Coexistence:** every row of the table in 3.1.
- **On by default:** no row for dormant users, nothing sent before the notice is seen, an old opt-out is carried over, unconfirmed addresses skipped.
- **Click:** first click wins, unknown key gives `204`, key gives no access.
- **Unsubscribe:** page load changes nothing, one-click works without cookies, works when globally off.
- **Copy:** every subject and body pair renders; no banned phrases.
- **Frontend:** key removed before analytics runs; click sent once and only when visible; settings form; unsubscribe page.
- **Account:** wipe and data download cover the new rows.

### Risks
- **Account deletion bug (existing):** ✅ Fixed (see `users/services/account_deletion_service.py`). `DeleteAccountAPIView` set `pending_deletion`, but the field is `pending_delete`, so `perform_account_wipe` never picks anyone up. Signing back in does not clear `delete_at` either, although the email says it cancels deletion. Reminders exclude anyone with `delete_at` set, so nobody waiting for deletion is emailed. Fix both parts together before launch.
- **Unwanted email:** people who never asked are more likely to mark reminders as spam. Watch unsubscribe and complaint rates from day one, and enable for testers first.
- **Morning bursts:** most users will stay on 09:00, and the single worker also runs timer jobs every 30 seconds. Keep one task per email, watch queue delay, and check Resend's current limits before launch.
- **Resend click tracking:** if enabled, it rewrites links and adds a second tracker. Confirm it is off.
- **Rate limiting:** existing endpoints limit by `ip`, and I found no proxy-header setting. Behind Render that may group all visitors together. Check before copying the pattern to click or unsubscribe.
- **Staggered deploys:** `web` migrates before the workers update. Keep migrations additive and leave the switch off until all three services are healthy.
- **Removing the schedule later:** Beat's database scheduler keeps old entries after they leave the code, so delete them in the admin too.

### Tasks
1. ✅ **2.1** Inactivity email: neutral copy, unsubscribe token, endpoints, page and headers. *Worth shipping even without the rest.*
2. ✅ **2.2** Reminder models, `GameSettings` fields, admin, account wipe and data download.
3. ✅ **2.3** Next-slot calculation with its tests. No sending yet.
4. ✅ **2.4** Settings API, plus recompute on time zone and day-start changes.
5. ✅ **2.5** Copy file, templates and send task.
6. ✅ **2.6** Scan, auto-pause, resume, record pruning, inactivity hand-over and Beat entry. Switch stays off.
7. **2.7** Click endpoint (✅ done) and frontend key handling.
8. **2.8** Preferences section, and the first-time notice with schedule creation on visit.
9. **2.9** Privacy policy and consent check (question 11), then a staging test with real inboxes.
10. **2.10** Enable for testers, then everyone.
11. **2.11** Read-only admin report: sent, clicked and same-day returns by variant, plus the groups in 3.4.

---

## 7. Phase 3: Badges and milestone bonuses

### Decision: use best streak, not current streak
Achievements are calculated live from a value. A badge based on the *current* streak would **disappear when the streak breaks**, which is loss framing. `max_login_streak` never goes down.

### Data model and migrations
None.

### API
- Add a `streak` entry to `ACHIEVEMENT_DEFINITIONS`: label "Best streak", thresholds 3, 7, 14, 30, 100 (five, to match `TIER_COLORS`).
- Add `player.user.max_login_streak` to the values. It shares the cached login query that `login_streak` already uses.
- The serializer shape is unchanged.
- Add a "Days shown up" badge from `days_logged_in`, thresholds 5, 20, 50, 150, 365. It rewards irregular attendance, which suits this audience better than streaks alone.
- Remove the `level` entry. Player level itself is unchanged. This leaves four badges: total time, activities, best streak, days shown up.

### Milestone bonuses
- Amounts: +50 XP at 5 days, +100 at 10, +300 at 30, then +300 every further 30 days.
- Pay extra XP when a streak **reaches** a milestone, on top of the normal daily XP. The bonus is not limited by `daily_login_max_xp`.
- Pay it **every time** a streak reaches the milestone, not only the first. After a break, that gives people something to look forward to.
- Add it inside `calculate_daily_login_reward`, which feeds both the award and the amount shown, so the two always match.
- **No award table is needed.** The reward runs once per logical day, and a run of days passes each milestone only once.
- Keep milestones and amounts in one small mapping next to the reward code. Move them to `GameSettings` only if you need to tune them without a deploy.
- Return the bonus separately as `login_milestone_bonus_xp`, so the login moment can say "5 days in a row: +50 XP". Do not announce missed or upcoming bonuses.

### Frontend
- Badges render from the API, so they appear automatically in the Infobar and on the Account page.
- Add a days unit to `formatAchievementValue`, so the tooltip reads "3 days to next tier".
- Remove the `level` special case in `AchievementBadges.tsx`, and check the row at mobile width with four badges.

### Tests
- The badge keeps its tier after a streak breaks. This is the key test.
- Milestone bonus paid on days 5, 10, 30, 60 and 90, not on days 4 or 6, not twice in one day, and again after a break and a new run of 5.
- Threshold boundaries, and a user with no logins.
- No extra login query per player.
- Existing tests to update: `PlayerAchievementGoalsTest` builds players without a `user`, and three tests in `users` and `api` expect exactly 3 achievements. The new count is 4, and level-based cases need replacing.
- Vitest for the days unit.

### Risks
- Before Phase 0, best streaks are too low for remembered users. Backfill narrows the gap but cannot recover days with no activity.
- Release the bonus after the backfill, so a filled-in streak does not pass a milestone unrewarded just after launch.
- Badges are not stored, so there is no "just earned" moment. Phase 4 needs stored awards; do not add them here.

### Tasks
1. **3.1** Add both badges and remove level in one change, so nobody's badge row shrinks first. Includes the days unit and test updates.
2. **3.2** Milestone XP bonus.

---

## 8. Phase 4 (later): Streak rewards

Outline only. Re-plan before building, and check Stripe's current documentation then.

- **Data model:** `StreakReward` with user, milestone, kind, `granted_at`, `expires_at`, `redeemed_at` and a Stripe reference. Unique on user and milestone, so each is granted once.
- **Free week, non-subscribers:** grant it locally, and have `is_premium` check for an active grant. **Do not create a `UserSubscription` row.** `has_previous_subscription` counts any row, so that would cost the user their normal free trial, and Stripe sync could deactivate it.
- **Subscribers:** use a Stripe discount or account credit. Extending `trial_end` would make them look like trial users and trigger trial emails.
- **API:** list rewards and claim one. Claiming must be idempotent.
- **Frontend:** a reward card on the Account page with a plain expiry date and no countdown.
- **Tests:** granted once, claimed once, trial eligibility unchanged, expiry, Stripe failure, every `is_premium` consumer including the admin filter in `users/filters.py`.
- **Risks:** time zone changes or multiple accounts used to farm rewards; a paid reward for unbroken streaks makes breaking one hurt more. Prefer total days as the trigger.
- **Tasks:** 4.1 model and granting; 4.2 local premium grant; 4.3 claim UI; 4.4 Stripe discount for subscribers.

---

## 9. Phase 5 (later): Sound

Outline only.

### Charging sound and sound setting
- Add a `sound__sound_effects` boolean preference, default on. It needs no migration, appears on the Preferences tab automatically, and should cover the two existing timer sounds too.
- Return it from `fetch_info`, so it is known before the first sound.
- **Constraint:** browsers block sound until the user interacts with the page. A login moment that plays by itself will be silent for most remembered users. If audio is not running, drop the sound; `playChime` would otherwise play it at the next click.

### Media player

- **Data model:** none at first. A fixed track list in code, with volume and last track in `localStorage`. Add these keys to `clearUserPreferences`.
- **API:** none. **Do not use `StoredFile`:** it holds files in PostgreSQL and reads them fully into memory, and the database has a 1 GB disk.
- **Hosting:** static files for a few short loops, object storage for a larger library.
- **Frontend:** one looping audio element mounted above the routes so it survives navigation, with play/pause, track and volume. Never autoplay. Keep it separate from the sound-effects setting.
- **Tests:** continues across routes, stops on logout, keyboard and screen-reader controls, load failure.
- **Risks:** audio licensing, mobile background playback limits, data use, and overlap with #602. Agree one audio approach there first.

**Tasks:** 5.1 audio approach with #602; 5.2 sound setting; 5.3 charging sound; 5.4 player and 2-3 loops; 5.5 saved volume and track; 5.6 more tracks.

---

## 10. Files likely to change

| File | Phase | Why |
|---|---|---|
| `users/models.py`, `users/migrations/` | 0, 1, 2 | Login source, seen date, unsubscribe token, reminder models |
| `users/services/login_services.py` | 0, 1, 3 | Visit recording; remove old messages; milestone bonus |
| `users/services/reminder_service.py` (**new**) | 2 | Next slot, scan, pause. Different rules from the inactivity service |
| `users/reminder_copy.py` (**new**) | 2 | Copy variants |
| `users/services/inactivity_reminder_service.py` | 2 | Copy, unsubscribe, then stop while reminders are live |
| `users/tasks.py`, `progress_rpg/celery.py` | 2 | Scan task, send task, schedule; account wipe |
| `users/dynamic_preferences_registry.py` | 5 | Sound setting |
| `users/achievements.py` | 3 | Badge definitions |
| `core/models.py`, `core/admin.py`, `core/migrations/` | 2 | Global switch and pause length |
| `api/views.py`, `api/serializers.py`, `api/urls.py` | 0, 1, 2 | Endpoints and `fetch_info` fields |
| `templates/emails/` | 2 | Reminder template (**new**), inactivity copy |
| `frontend/src/hooks/useBootstrapGameData.ts`, `context/GameContext.tsx`, `types/` | 0, 1 | New fields and day rollover |
| `frontend/src/components/SupportFlow/`, `ActivityInput/useActivityInput.ts` | 1 | Login moment and gate |
| `frontend/src/utils/sounds.ts` | 5 | Charging sound and setting |
| `frontend/src/main.tsx`, `utils/reminderClick.ts` (**new**) | 2 | Capture and remove the key |
| `frontend/src/pages/Account/`, unsubscribe page (**new**), `routes/` | 2 | Settings and unsubscribe |
| `frontend/src/components/Achievements/achievementUtils.ts` | 3 | Days unit |
| `docs/legal/privacy-policy.md`, `PrivacyPolicyPage.tsx` | 2 | Disclosure |

Documentation note: `CLAUDE.md` points to `docs/internal/`, which does not exist. The files are in `docs/architecture/` and `docs/operations/`.

---

## 11. Recommended order

1. **0.1, 0.2, 0.3** so data starts improving at once.
2. **1.1, 1.2** to remove the reset message and close #809.
3. **2.1** for unsubscribe and neutral copy.
4. **3.1, 3.2**, small and high value once visits are counted.
5. **1.3, 1.4**, the login moment.
6. **2.2 to 2.11**, reminders.
7. Phases 4 and 5, re-planned separately.

During development, run only the relevant test files. Ask the maintainer to run the full Vitest and Playwright suites.

---

## 12. Open questions

Original numbers are kept. Everything not listed is decided.

**Needed before reminders launch**

11. Who can check the privacy wording and email consent rules? Reminders being on by default makes this a launch requirement.
21. How often should default reminders go out? *Recommended: every 3 days, about 4 emails before the 14-day pause. Daily would mean about 13 to someone who never asked.*
22. Is it right to retire the 7-day email once reminders are live (3.1)? *Recommended: yes.*

**Assumed unless changed**

20. Success measure: more new users visiting on 3 or more days in their second week.
12. Phase 4 rewards trigger on total days, not streaks.
