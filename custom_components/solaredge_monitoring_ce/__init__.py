"""SolarEdge Monitoring CE: Home Assistant-integratie voor de interne API van monitoring.solaredge.com."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.typing import ConfigType

from .api import (
    AuthenticationError,
    AuthTokens,
    CognitoAuthenticator,
    SolarEdgeError,
    SolarEdgeMonitoringClient,
    TokenManager,
)
from .const import CONF_SITE_ID, CONF_TOKENS, DOMAIN
from .coordinator import SolarEdgeRuntimeData
from .discovery import async_discover
from .entity import async_register_devices
from .migration import MigrationError, async_migrate_old_entry
from .restore import async_restore_devices, async_restore_entities
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.WEATHER]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type SolarEdgeConfigEntry = ConfigEntry[SolarEdgeRuntimeData]


def create_client(hass: HomeAssistant, entry: ConfigEntry) -> SolarEdgeMonitoringClient:
    """Client met eigen sessie (cookie jar voor Cloudflare) en tokenbeheer dat nieuwe tokens in de entry bewaart."""
    session = async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar())

    def save_tokens(tokens: AuthTokens) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKENS: tokens.as_dict()})

    manager = TokenManager(
        CognitoAuthenticator(session),
        entry.data[CONF_USERNAME],
        entry.data.get(CONF_PASSWORD),
        AuthTokens.from_dict(entry.data.get(CONF_TOKENS)),
        save_tokens,
    )
    return SolarEdgeMonitoringClient(session, manager)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registreer de acties van de integratie."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SolarEdgeConfigEntry) -> bool:
    """Ontdek de site, start de coordinators en de platforms."""
    # Eerst een oude installatie overzetten, zodat de entities hun entity_id en historie houden (ook als SolarEdge
    # onbereikbaar is). Mislukt dat, dan geen entities aanmaken: die zouden met _2 naast de oude komen te staan.
    try:
        await async_migrate_old_entry(hass, entry)
    except MigrationError as err:
        raise ConfigEntryError(str(err)) from err

    client = create_client(hass, entry)
    try:
        model = await async_discover(client, entry.data[CONF_SITE_ID])
    except AuthenticationError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except (SolarEdgeError, aiohttp.ClientError, TimeoutError) as err:
        raise ConfigEntryNotReady(f"SolarEdge niet bereikbaar: {err}") from err

    runtime = SolarEdgeRuntimeData.create(hass, entry, client, model)
    runtime.static.async_set_updated_data({"model": model})
    await asyncio.gather(*(c.async_config_entry_first_refresh() for c in runtime.coordinators))
    entry.runtime_data = runtime

    # Was de oude installatie al verwijderd, dan de entities met hun oude entity_id terugzetten (historie loopt door).
    # Pas na het ophalen, zodat een mislukte start alles voor de volgende poging laat.
    restored = async_restore_entities(hass, entry, model.site_id)

    # Devices eerst registreren (ouders voor kinderen), daarna de entities
    async_register_devices(hass, entry, model, include_optimizers=runtime.panels is not None)
    if restored:
        async_restore_devices(hass, entry)
    _remove_import_button(hass, model.site_id)
    _track_window_opening(hass, entry, runtime)

    # Na een wijziging van de opties herlaadt OptionsFlowWithReload de integratie zelf
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _track_window_opening(hass: HomeAssistant, entry: SolarEdgeConfigEntry, runtime: SolarEdgeRuntimeData) -> None:
    """Haal direct op zodra het updatevenster opengaat, in plaats van te wachten op de volgende reguliere poll."""
    window = runtime.window
    if window is None or not window.limited:
        return
    was_open = window.is_open()

    @callback
    def _check(now: datetime) -> None:
        nonlocal was_open
        is_open = window.is_open()
        if is_open and not was_open:
            _LOGGER.debug("Updatevenster geopend; productiedata wordt opgehaald")
            for coordinator in runtime.windowed:
                entry.async_create_task(hass, coordinator.async_request_refresh())
        was_open = is_open

    entry.async_on_unload(async_track_time_change(hass, _check, second=0))


def _remove_import_button(hass: HomeAssistant, site_id: int) -> None:
    """Ruim de vervallen knop *Historie importeren* op uit eerdere versies (importeren gaat via actie en opties)."""
    registry = er.async_get(hass)
    if entity_id := registry.async_get_entity_id(Platform.BUTTON, DOMAIN, f"{site_id}_site_import_energy_history"):
        registry.async_remove(entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: SolarEdgeConfigEntry) -> bool:
    """Stop de platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
