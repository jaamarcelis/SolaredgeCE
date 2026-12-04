"""Updatevenster: buiten het venster geen productiedata ophalen, wel weer/alerts; bij openen direct ophalen."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.solaredge_monitoring_ce.const import (
    CONF_LIVE_INTERVAL,
    CONF_SUNRISE_ENTITY,
    CONF_SUNSET_ENTITY,
    CONF_UPDATE_WINDOW,
    CONF_WINDOW_END,
    CONF_WINDOW_START,
)
from custom_components.solaredge_monitoring_ce.update_window import in_window
from tests.fake_session import FakeSession

LIVE = "power-flow/v2/sites"
WEATHER = "weather/sites/"


def local(hour: int, minute: int = 0, days: int = 0) -> datetime:
    """Vandaag (plus ``days``) om ``hour:minute`` in de tijdzone van HA."""
    today = dt_util.now().date() + timedelta(days=days)
    return datetime(today.year, today.month, today.day, hour, minute, tzinfo=dt_util.get_default_time_zone())


def count(session: FakeSession, fragment: str) -> int:
    return sum(fragment in call.url for call in session.calls)


async def setup(hass: HomeAssistant, entry: MockConfigEntry, session: FakeSession, options: dict) -> None:
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options=options)
    with patch("custom_components.solaredge_monitoring_ce.async_create_clientsession", return_value=session):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("now", "start", "end", "expected"),
    [
        (time(12), time(6), time(22), True),
        (time(6), time(6), time(22), True),  # begin telt mee
        (time(22), time(6), time(22), False),  # eind niet
        (time(3), time(6), time(22), False),
        (time(23), time(22), time(6), True),  # over middernacht
        (time(3), time(22), time(6), True),
        (time(12), time(22), time(6), False),
    ],
)
def test_in_window(now: time, start: time, end: time, expected: bool) -> None:
    assert in_window(now, start, end) is expected


async def test_closed_window_keeps_last_values(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(local(3))
    options = {CONF_UPDATE_WINDOW: "time", CONF_WINDOW_START: "06:00:00", CONF_WINDOW_END: "22:00:00"}
    await setup(hass, config_entry, api_session, options)
    runtime = config_entry.runtime_data

    # De eerste refresh gebeurt altijd, ook buiten het venster
    assert count(api_session, LIVE) == 1
    data = runtime.live.data
    assert data is not None

    await runtime.live.async_refresh()
    await runtime.info.async_refresh()
    assert count(api_session, LIVE) == 1  # niet opgehaald
    assert runtime.live.data is data
    assert runtime.live.last_update_success
    assert count(api_session, WEATHER) == 2  # info volgt het venster niet


async def test_window_opening_triggers_refresh(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(local(5, 59))
    options = {
        CONF_UPDATE_WINDOW: "time",
        CONF_WINDOW_START: "06:00:00",
        CONF_WINDOW_END: "22:00:00",
        CONF_LIVE_INTERVAL: 3600,  # de reguliere poll mag hier niet meetellen
    }
    await setup(hass, config_entry, api_session, options)
    assert count(api_session, LIVE) == 1

    freezer.move_to(local(6))
    async_fire_time_changed(hass, local(6))
    await hass.async_block_till_done()
    assert count(api_session, LIVE) == 2


async def test_sun_window_uses_time_of_day(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(local(12))
    # Zoals sensor.sun_next_rising: midden op de dag ligt de volgende opkomst morgen
    hass.states.async_set("sensor.rise", local(8, days=1).isoformat(), {"device_class": "timestamp"})
    hass.states.async_set("sensor.set", local(17).isoformat(), {"device_class": "timestamp"})
    options = {CONF_UPDATE_WINDOW: "sun", CONF_SUNRISE_ENTITY: "sensor.rise", CONF_SUNSET_ENTITY: "sensor.set"}
    await setup(hass, config_entry, api_session, options)
    runtime = config_entry.runtime_data

    await runtime.live.async_refresh()
    assert count(api_session, LIVE) == 2  # open

    freezer.move_to(local(20))
    await runtime.live.async_refresh()
    assert count(api_session, LIVE) == 2  # dicht


async def test_sun_window_without_valid_sensor_fetches_anyway(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(local(3))
    hass.states.async_set("sensor.set", "unavailable")
    options = {CONF_UPDATE_WINDOW: "sun", CONF_SUNRISE_ENTITY: "sensor.missing", CONF_SUNSET_ENTITY: "sensor.set"}
    await setup(hass, config_entry, api_session, options)

    await config_entry.runtime_data.live.async_refresh()
    assert count(api_session, LIVE) == 2
