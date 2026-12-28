from dj_rest_auth import urls as auth_urls
from rest_framework_simplejwt.views import TokenVerifyView

from django.urls import path, include, register_converter
from rest_framework.routers import DefaultRouter

from .views import (
    CustomRegisterView,
    ConfirmEmailView,
    MeViewSet,
    TutorialStepViewSet,
    FetchInfoAPIView,
    GameSettingsAPIView,
    DownloadUserDataAPIView,
    DeleteAccountAPIView,
    CustomTokenObtainPairView,
    CustomTokenRefreshView,
    AppConfigView,
    WaitlistSignupAPIView,
    RegistrationStatusAPIView,
    WaitlistJoinAPIView,
    ReminderClickAPIView,
    ReminderUnsubscribeAPIView,
    ReminderUnsubscribeOneClickAPIView,
)

from character.views import CharacterViewSet
from gameplay.views import ActivityTimerViewSet
from locations.views import PopulationCentreViewSet
from progression.views import (
    PlayerActivityViewSet,
    CharacterActivityViewSet,
    PlayerSkillViewSet,
    CategoryViewSet,
    ProjectViewSet,
    TaskViewSet,
    NoteViewSet,
    RoleViewSet,
    SkillGroupViewSet,
    SkillDefinitionViewSet,
    SuggestedActivityViewSet,
    ActivityDefinitionViewSet,
)
from server_management.views import maintenance_status
from users.views import PlayerViewSet

from locations.views import (
    PopulationCentreMapView,
    InitialMapCentreView,
    MapCharacterDetailView,
    MapViewportView,
    MapWorldBoundsView,
)


class KeyConverter:
    regex = "[^/]+"

    def to_python(self, value):
        from urllib.parse import unquote

        return unquote(value)

    def to_url(self, value):
        from urllib.parse import quote

        return quote(value)


register_converter(KeyConverter, "key")

router = DefaultRouter()
router.register(r"me", MeViewSet, basename="me")
router.register(r"tutorial-steps", TutorialStepViewSet, basename="tutorial-step")
router.register(r"player", PlayerViewSet, basename="player")
router.register(r"character", CharacterViewSet, basename="character")
router.register(r"skills", PlayerSkillViewSet, basename="skills")
router.register(r"projects", ProjectViewSet, basename="projects")
router.register(r"tasks", TaskViewSet, basename="tasks")
router.register(r"notes", NoteViewSet, basename="notes")
router.register(r"player-activities", PlayerActivityViewSet, basename="playeractivity")
router.register(
    r"character-activities", CharacterActivityViewSet, basename="characteractivity"
)
router.register(r"categories", CategoryViewSet, basename="category")
router.register(
    r"population-centres", PopulationCentreViewSet, basename="populationcentre"
)
router.register(r"activity_timers", ActivityTimerViewSet, basename="activitytimer")
router.register(r"roles", RoleViewSet, basename="role")
router.register(r"skill-groups", SkillGroupViewSet, basename="skillgroup")
router.register(
    r"skill-definitions", SkillDefinitionViewSet, basename="skilldefinition"
)
router.register(
    r"suggested-activities", SuggestedActivityViewSet, basename="suggestedactivity"
)
router.register(
    r"activity-definitions", ActivityDefinitionViewSet, basename="activitydefinition"
)

urlpatterns = [
    # General urls
    path("", include(router.urls)),
    path("payments/", include("payments.urls")),
    path("maintenance_status/", maintenance_status, name="maintenance_status"),
    path("app_config/", AppConfigView.as_view(), name="app_config"),
    path("game_settings/", GameSettingsAPIView.as_view(), name="game_settings"),
    path("fetch_info/", FetchInfoAPIView.as_view(), name="fetch_info"),
    path("waitlist_signup/", WaitlistSignupAPIView.as_view(), name="waitlist_signup"),
    path(
        "registration_status/",
        RegistrationStatusAPIView.as_view(),
        name="registration_status",
    ),
    path("waitlist_join/", WaitlistJoinAPIView.as_view(), name="waitlist_join"),
    # Used from emails, so none of these need a login
    path("reminders/click/", ReminderClickAPIView.as_view(), name="reminder_click"),
    path(
        "reminders/unsubscribe/",
        ReminderUnsubscribeAPIView.as_view(),
        name="reminder_unsubscribe",
    ),
    path(
        "reminders/unsubscribe/<str:token>/",
        ReminderUnsubscribeOneClickAPIView.as_view(),
        name="reminder_unsubscribe_one_click",
    ),
    # Auth urls
    path("auth/", include(auth_urls)),
    path("auth/jwt/create/", CustomTokenObtainPairView.as_view(), name="jwt_create"),
    path("auth/jwt/refresh/", CustomTokenRefreshView.as_view(), name="jwt_refresh"),
    path("auth/jwt/verify/", TokenVerifyView.as_view(), name="jwt_verify"),
    # Registration urls
    path("auth/registration/", CustomRegisterView.as_view(), name="custom_register"),
    path(
        "auth/confirm_email/<key:key>/",
        ConfirmEmailView.as_view(),
        name="confirm_email",
    ),
    # Account urls
    path(
        "download_user_data/",
        DownloadUserDataAPIView.as_view(),
        name="api_download_user_data",
    ),
    path("delete_account/", DeleteAccountAPIView.as_view(), name="api_delete_account"),
    # Other urls
    path(
        "population-centres/<int:pk>/map/",
        PopulationCentreMapView.as_view(),
        name="populationcentre-map",
    ),
    path(
        "map/initial-centre/",
        InitialMapCentreView.as_view(),
        name="map-initial-centre",
    ),
    path(
        "map/viewport/",
        MapViewportView.as_view(),
        name="map-viewport",
    ),
    path(
        "map/world-bounds/",
        MapWorldBoundsView.as_view(),
        name="map-world-bounds",
    ),
    path(
        "map/characters/<int:pk>/",
        MapCharacterDetailView.as_view(),
        name="map-character-detail",
    ),
]
