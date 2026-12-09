"""Strava data source — cardio activities (runs, rides, etc.)."""

from .. import db
from ..analysis import (
    RateLimitError,
    StravaAuthError,
    build_precomputed_brief,
    condense_streams_for_deep_dive,
    deep_dive_system_prompt,
    deep_dive_system_prompt_local,
    fetch_activity_streams,
)
from ..auth import get_access_token
from ..config import get_settings
from ..sync import reanalyze as reanalyze_activities, sync_activities
from ..units import DEFAULT_UNIT_SYSTEM, UnitSystem
from .base import AuthError, ConfigurationError, NoDataError


class StravaSource:
    """DataSource implementation backed by Strava."""

    source_name = "strava"

    def is_configured(self) -> bool:
        s = get_settings()
        return bool(s.strava_client_id and s.strava_client_secret)

    def fetch_and_cache_streams(self, activity_id: int) -> dict[str, list]:
        """Fetch streams from Strava and persist them locally if non-empty."""
        settings = get_settings()
        if not settings.strava_client_id or not settings.strava_client_secret:
            raise ConfigurationError("Strava credentials not configured")

        try:
            access_token = get_access_token(
                settings.strava_client_id, settings.strava_client_secret
            )
        except Exception as exc:
            raise AuthError(f"Could not get Strava token: {exc}") from exc

        try:
            streams = fetch_activity_streams(activity_id, access_token)
        except RateLimitError:
            raise
        except StravaAuthError as exc:
            raise AuthError(str(exc)) from exc
        except Exception as exc:
            raise RuntimeError(f"Failed to fetch stream data from Strava: {exc}") from exc

        if streams:
            db.save_activity_streams(activity_id, streams)
        return streams

    def build_deep_dive_content(
        self, activity, backend, units: UnitSystem = DEFAULT_UNIT_SYSTEM
    ) -> tuple[str, str]:
        streams = db.get_activity_streams(activity.id)
        if streams is None:
            streams = self.fetch_and_cache_streams(activity.id)

        if not streams:
            raise NoDataError(
                "No stream data available for this activity (manual entry or GPS disabled)"
            )

        activity_dict = activity.model_dump()
        if backend.prefers_precomputed_brief:
            system_prompt = deep_dive_system_prompt_local(units)
            user_content = build_precomputed_brief(streams, activity_dict, units=units)
        else:
            system_prompt = deep_dive_system_prompt(units)
            user_content = condense_streams_for_deep_dive(streams, activity_dict, units=units)

        return system_prompt, user_content

    def sync(self, full: bool = False) -> int:
        settings = get_settings()
        if not settings.strava_client_id or not settings.strava_client_secret:
            raise ConfigurationError("Strava credentials not configured")

        try:
            access_token = get_access_token(
                settings.strava_client_id, settings.strava_client_secret
            )
        except Exception as exc:
            raise AuthError(f"Could not get Strava token: {exc}") from exc
        return sync_activities(access_token, full=full)

    def reanalyze(self, restart: bool) -> dict:
        token_cache: list[str] = []

        def lazy_token() -> str:
            if token_cache:
                return token_cache[0]
            settings = get_settings()
            if not settings.strava_client_id or not settings.strava_client_secret:
                raise ConfigurationError("Strava credentials not configured")
            try:
                tok = get_access_token(settings.strava_client_id, settings.strava_client_secret)
            except Exception as exc:
                raise AuthError(f"Could not get Strava token: {exc}") from exc
            token_cache.append(tok)
            return tok

        try:
            return reanalyze_activities(lazy_token, restart=restart)
        except StravaAuthError as exc:
            raise AuthError(str(exc)) from exc
