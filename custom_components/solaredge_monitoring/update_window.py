"""Updatevenster: productiedata alleen ophalen tussen twee tijden of tussen zonsopgang en zonsondergang."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import time
import logging
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SUNRISE_ENTITY,
    CONF_SUNSET_ENTITY,
    CONF_UPDATE_WINDOW,
    CONF_WINDOW_END,
    CONF_WINDOW_START,
    DEFAULT_WINDOW_END,
    DEFAULT_WINDOW_START,
    UPDATE_WINDOW_ALWAYS,
    UPDATE_WINDOW_SUN,
    UPDATE_WINDOW_TIME,
)

_LOGGER = logging.getLogger(__name__)


def in_window(now: time, start: time, end: time) -> bool:
    """``True`` als ``now`` in [start, end) valt; ligt ``start`` na ``end``, dan loopt het venster over middernacht."""
    if start <= end:
        return start <= now < end
    return now >= start or now < end


class UpdateWindow:
    """Bepaalt of de beperkte coordinators nu mogen ophalen."""

    def __init__(self, hass: HomeAssistant, options: Mapping[str, Any]) -> None:
        """Lees de stand en de bijbehorende instellingen uit de opties."""
        self.hass = hass
        self.mode: str = options.get(CONF_UPDATE_WINDOW, UPDATE_WINDOW_ALWAYS)
        self._start = time.fromisoformat(options.get(CONF_WINDOW_START) or DEFAULT_WINDOW_START)
        self._end = time.fromisoformat(options.get(CONF_WINDOW_END) or DEFAULT_WINDOW_END)
        self._sunrise_entity: str | None = options.get(CONF_SUNRISE_ENTITY)
        self._sunset_entity: str | None = options.get(CONF_SUNSET_ENTITY)
        self._warned = False

    @property
    def limited(self) -> bool:
        """``True`` als er een venster ingesteld is."""
        return self.mode in (UPDATE_WINDOW_TIME, UPDATE_WINDOW_SUN)

    def is_open(self) -> bool:
        """Mag er nu opgehaald worden? Bij een onleesbare zon-sensor: ja (liever data dan een gat)."""
        now = dt_util.now()
        if self.mode == UPDATE_WINDOW_TIME:
            return in_window(now.time(), self._start, self._end)
        if self.mode == UPDATE_WINDOW_SUN:
            sunrise = self._entity_time(self._sunrise_entity)
            sunset = self._entity_time(self._sunset_entity)
            if sunrise is None or sunset is None:
                if not self._warned:
                    _LOGGER.warning(
                        "Updatevenster: %s of %s heeft geen geldige tijd; er wordt gewoon opgehaald",
                        self._sunrise_entity,
                        self._sunset_entity,
                    )
                    self._warned = True
                return True
            self._warned = False
            return in_window(now.time(), sunrise, sunset)
        return True

    def _entity_time(self, entity_id: str | None) -> time | None:
        """Tijd van de dag (lokaal) uit een timestamp-sensor; de datum telt niet mee (werkt ook met 'volgende' opkomst)."""
        if not entity_id or (state := self.hass.states.get(entity_id)) is None:
            return None
        if state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        parsed = dt_util.parse_datetime(state.state)
        if parsed is None:
            return None
        return dt_util.as_local(parsed).time().replace(tzinfo=None)
