"""Overzetten van een installatie van de oude integratie (``solaredge_monitoring``) naar deze.

De config flow schakelt de oude installatie uit en maakt de nieuwe aan met ``migrate_from`` in de data. Bij de eerste
start verhuizen de devices en entities van de oude installatie naar de nieuwe. De entity_id's blijven gelijk, en
daarmee ook de historie en statistieken: die hangen aan de entity_id. Daarna wordt de oude installatie verwijderd.
Elke stap slaat over wat al gedaan is, zodat een mislukte poging bij de volgende start opnieuw kan.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import entity_sources
from homeassistant.helpers.storage import Store

from .const import CONF_MIGRATE_FROM, DOMAIN, OLD_DOMAIN
from .history_limits import STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


class MigrationError(HomeAssistantError):
    """Het overzetten van de oude installatie is mislukt; de oude installatie blijft bestaan."""


async def async_migrate_old_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Zet de oude installatie uit ``entry.data[migrate_from]`` over naar ``entry``."""
    old_id: str | None = entry.data.get(CONF_MIGRATE_FROM)
    if not old_id:
        return

    if (old := hass.config_entries.async_get_entry(old_id)) is not None:
        _check_not_loaded(hass, old_id)
        # Eerst de entities: verhuist een device naar een andere installatie, dan verwijdert Home Assistant de entities
        # die nog bij de oude installatie horen.
        entities = _move_entities(hass, old_id, entry.entry_id)
        devices = _move_devices(hass, old_id, entry.entry_id)
        _LOGGER.info("%d devices en %d entities overgezet van %s (%s)", devices, entities, OLD_DOMAIN, old.title or old_id)

    await _move_history_limits(hass, old_id, entry.entry_id)

    if old is not None:
        await hass.config_entries.async_remove(old_id)
        _LOGGER.info("Oude installatie %s (%s) verwijderd", old.title or old_id, OLD_DOMAIN)

    hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != CONF_MIGRATE_FROM})


def _check_not_loaded(hass: HomeAssistant, old_id: str) -> None:
    """Verander niets zolang de oude integratie nog entities heeft draaien."""
    loaded = entity_sources(hass)
    if running := [e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), old_id) if e.entity_id in loaded]:
        raise MigrationError(f"De oude installatie draait nog ({len(running)} entities geladen, o.a. {running[0]})")


def _move_devices(hass: HomeAssistant, old_id: str, new_id: str) -> int:
    """Verhuis de devices naar de nieuwe installatie, met identifiers onder het nieuwe domein.

    Het device-ID blijft gelijk, en daarmee ``via_device_id``, gebiedsindeling en de naam die de gebruiker gaf. Devices die
    door het uitschakelen van de oude installatie uit stonden, gaan weer aan.
    """
    registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(registry, old_id)
    for device in devices:
        registry.async_update_device(
            device.id,
            new_config_entry_id=new_id,
            new_identifiers={(DOMAIN if domain == OLD_DOMAIN else domain, value) for domain, value in device.identifiers},
            disabled_by=None if device.disabled_by is dr.DeviceEntryDisabler.CONFIG_ENTRY else device.disabled_by,
        )
    return len(devices)


def _move_entities(hass: HomeAssistant, old_id: str, new_id: str) -> int:
    """Zet de entities over naar het nieuwe platform; entity_id, unique_id en device blijven gelijk."""
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, old_id)
    for entity in entities:
        try:
            registry.async_update_entity_platform(entity.entity_id, DOMAIN, new_config_entry_id=new_id)
        except ValueError as err:  # nog geladen door de oude integratie
            raise MigrationError(f"{entity.entity_id} kan niet worden overgezet: {err}") from err
        if entity.disabled_by is er.RegistryEntryDisabler.CONFIG_ENTRY:
            registry.async_update_entity(entity.entity_id, disabled_by=None)
    return len(entities)


async def _move_history_limits(hass: HomeAssistant, old_id: str, new_id: str) -> None:
    """Neem de geleerde historielimieten mee."""
    old_store: Store[dict] = Store(hass, STORAGE_VERSION, f"{OLD_DOMAIN}.history_limits.{old_id}")
    if (data := await old_store.async_load()) is None:
        return
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.history_limits.{new_id}").async_save(data)
    await old_store.async_remove()
