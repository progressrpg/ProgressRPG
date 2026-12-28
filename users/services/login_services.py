from datetime import timedelta

from django.db import transaction

from progression.day_boundaries import current_logical_date, logical_day_bounds
from users.models import CustomUser, Player, UserLogin

LOGIN_STATE_NONE = "none"
LOGIN_STATE_FIRST_LOGIN_EVER = "first_login_ever"
LOGIN_STATE_ALREADY_LOGGED_TODAY = "already_logged_today"
LOGIN_STATE_STREAK_CONTINUES = "streak_continues"
LOGIN_STATE_STREAK_RESET = "streak_reset"

LOGIN_REWARD_BASE_XP = 10
LOGIN_REWARD_STREAK_STEP_XP = 2
LOGIN_REWARD_MAX_XP = 20


def record_daily_visit(user) -> bool:
    """
    Everything opening the app does: count today's login, and create or
    resume the user's reminder schedule. Returns True if this call recorded
    the day's first login.
    """
    from users.services import reminder_service

    is_first = _record_daily_login(user)
    # Not only on the first login of the day: after typing a password that has
    # already been recorded by the time the app opens.
    reminder_service.handle_visit(user)
    return is_first


def _record_daily_login(user) -> bool:
    """
    Count opening the app as a login, at most once per logical day.

    Remembered sessions last for weeks without a password login, so without
    this a player who opens the app every day would lose their streak.
    Returns True if this call recorded the day's first login.

    The user row is locked because two tabs opening together would otherwise
    both see "no login yet" and each award the daily XP (via UserLogin's
    post_save signal).
    """
    with transaction.atomic():
        CustomUser.objects.select_for_update(no_key=True).only("pk").get(pk=user.pk)

        if UserLogin.objects.filter(
            user=user, logical_date=current_logical_date(user)
        ).exists():
            return False

        # Login stats are cached on the instance; anything cached before now
        # would leave today out of the streak used for the reward.
        user.__dict__.pop("_ordered_logins_cache", None)
        UserLogin.objects.create(user=user, source=UserLogin.Source.VISIT)
        return True


def get_login_payload(user) -> dict:
    """
    Login fields for API responses: the login state, whether today's login
    moment is still to be shown, and when the player's current day ends so an
    open tab knows when to record the next visit.
    """
    today = current_logical_date(user)
    _, day_end = logical_day_bounds(user, today)
    login_state = get_login_state(user)

    show_login_moment = False
    if login_state["login_state"] != LOGIN_STATE_NONE:
        seen_on = user.player.login_moment_seen_on
        # "<" not "!=": changing timezone can move today back a day, which
        # shouldn't show it again.
        show_login_moment = seen_on is None or seen_on < today

    return {
        **login_state,
        "days_logged_in": user.days_logged_in,
        "show_login_moment": show_login_moment,
        "logical_day_ends_at": day_end.isoformat(),
    }


def mark_login_moment_seen(user) -> None:
    """Record that today's login moment has been shown to the player."""
    # A queryset update, so this can't write back other stale player fields.
    Player.objects.filter(user=user).update(
        login_moment_seen_on=current_logical_date(user)
    )


def get_login_state(user):
    """Return normalized login state used by API consumers."""
    player = getattr(user, "player", None)
    if not player:
        return {
            "login_state": LOGIN_STATE_NONE,
            "login_streak": 0,
            "login_event_at": None,
            "login_reward_xp": 0,
        }

    latest_login = user.logins.order_by("-timestamp").first()
    if not latest_login:
        return {
            "login_state": LOGIN_STATE_NONE,
            "login_streak": 0,
            "login_event_at": None,
            "login_reward_xp": 0,
        }

    login_event_at = latest_login.timestamp.isoformat()

    streak = UserLogin.current_login_streak(user)
    if not latest_login.is_first_login_of_day():
        return {
            "login_state": LOGIN_STATE_ALREADY_LOGGED_TODAY,
            "login_streak": streak,
            "login_event_at": login_event_at,
            "login_reward_xp": 0,
        }

    previous_login = (
        user.logins.filter(timestamp__lt=latest_login.timestamp)
        .order_by("-timestamp")
        .first()
    )

    if not previous_login:
        state = LOGIN_STATE_FIRST_LOGIN_EVER
    else:
        previous_login_day = previous_login.local_date()
        latest_login_day = latest_login.local_date()
        if previous_login_day == latest_login_day - timedelta(days=1):
            state = LOGIN_STATE_STREAK_CONTINUES
        else:
            state = LOGIN_STATE_STREAK_RESET

    return {
        "login_state": state,
        "login_streak": streak,
        "login_event_at": login_event_at,
        "login_reward_xp": calculate_daily_login_reward(state, streak),
    }


def calculate_daily_login_reward(login_state: str, streak: int) -> int:
    """Return XP reward for a qualifying daily login event."""
    if login_state == LOGIN_STATE_ALREADY_LOGGED_TODAY:
        return 0

    from core.models import GameSettings

    settings = GameSettings.current()
    base_xp = settings.daily_login_base_xp
    streak_step = settings.daily_login_streak_step_xp
    max_xp = settings.daily_login_max_xp

    if login_state == LOGIN_STATE_STREAK_CONTINUES:
        streak_bonus = max(streak - 1, 0) * streak_step
        return min(base_xp + streak_bonus, max_xp)

    return base_xp


def handle_first_login_of_day(user):
    """Apply the daily login reward."""
    login_state_data = get_login_state(user)
    reward_xp = calculate_daily_login_reward(
        login_state=login_state_data["login_state"],
        streak=login_state_data["login_streak"],
    )

    if reward_xp > 0:
        user.player.add_xp(reward_xp)
