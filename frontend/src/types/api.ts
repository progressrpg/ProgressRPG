/**
 * Generic API response shapes shared across all endpoints.
 */

/** Standard DRF paginated list response */
export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

/** Standard error response body */
export interface ApiErrorResponse {
  error?: string;
  detail?: string;
  [field: string]: string | string[] | undefined;
}

/** Auth token pair returned on login */
export interface TokenPair {
  access_token: string;
  refresh_token: string;
}

/** Auth token returned on refresh */
export interface AccessTokenResponse {
  access_token: string;
}

/** Checkout session URL response */
export interface CheckoutSessionResponse {
  url: string;
}

/** App config (public, unauthenticated) */
export interface AppConfig {
  stripe_live_mode: boolean;
  stripe_billing_portal_url: string;
  feature_flags: Record<string, string>;
  trial_period_days: number;
}

/** One registered per-user setting (users/dynamic_preferences_registry.py on
 * the backend), with the current user's value. `type` is always "boolean"
 * for now - the only kind of preference registered so far. */
export interface UserPreference {
  key: string;
  section: string;
  name: string;
  verbose_name: string;
  help_text: string;
  type: 'boolean';
  value: boolean;
}

export interface UserPreferencesResponse {
  preferences: UserPreference[];
}

/** One IANA timezone name accepted by PATCH /me/user_settings/, with a
 * display label (api/views.py MeViewSet.timezone_choices). */
export interface TimezoneChoice {
  value: string;
  label: string;
}

export interface TimezoneChoicesResponse {
  timezones: TimezoneChoice[];
}

/** Registration status (public, unauthenticated) */
export interface RegistrationStatus {
  registration_open: boolean;
  registration_enabled: boolean;
  self_serve_registration: boolean;
  /** Which waitlist signup flow the "join the waitlist" forms should use. */
  waitlist_signup_provider: 'mailchimp' | 'internal';
  /** Public Cloudflare Turnstile site key; empty when Turnstile is unconfigured. */
  turnstile_site_key?: string;
}

/** Game settings returned in fetch_info and /game_settings/ */
export interface GameSettings {
  free_timer_limit_seconds: number;
  daily_login_base_xp: number;
  daily_login_streak_step_xp: number;
  daily_login_max_xp: number;
  premium_activity_xp_multiplier: number;
  default_activity_xp_per_second: number;
  activity_search_includes_tasks: boolean;
}

/** Login fields shared by /fetch_info/ and POST /me/record_visit/ */
export interface LoginPayload {
  login_state: LoginState;
  login_streak: number;
  login_event_at: string | null;
  login_reward_xp: number;
  /** Total days the player has shown up, streak or not. */
  days_logged_in: number;
  /** True until today's welcome message has been shown, on any device. */
  show_login_moment: boolean;
  /** When the player's current day ends, in their own timezone and cutoff. */
  logical_day_ends_at: string;
}

/** Bootstrap response from /fetch_info/ */
export interface FetchInfoResponse extends LoginPayload {
  success: boolean;
  message: string;
  build_number: string;
  player: Player;
  character: Character | null;
  activity_timer: ActivityTimerApiData | null;
  population_centre: PopulationCentre | null;
  xp_mods: XpModifier[];
  announcement_unread_count: number;
  free_timer_limit_seconds: number;
  game_settings: GameSettings;
  online_count: number;
}

export interface AnnouncementListResponse {
  unread_count: number;
  results: Announcement[];
}

export interface AnnouncementUnreadCountResponse {
  unread_count: number;
}

export interface AnnouncementReadMutationResponse {
  success: boolean;
  unread_count: number;
}

/** Response from POST /player-activities/log_offline/ */
export interface OfflineActivityLogResponse {
  success: boolean;
  message: string;
  activity: PlayerActivity;
  xp_gained: number;
  xp_eligible_seconds: number;
  level_ups: number[];
}

// Forward references resolved in domain.ts
import type { Player } from "./domain";
import type { Character } from "./domain";
import type { Announcement } from "./domain";
import type { ActivityTimerApiData } from "./timers";
import type { PopulationCentre } from "./domain";
import type { XpModifier } from "./domain";
import type { PlayerActivity } from "./domain";
import type { LoginState } from "./enums";
