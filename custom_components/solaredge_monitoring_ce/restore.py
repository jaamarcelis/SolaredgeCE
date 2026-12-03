"""Herstel na een verwijderde installatie van de oude integratie (``solaredge_monitoring``).

De Marketplace (HACS) wil de oude code pas verwijderen als de oude installatie weg is. Home Assistant bewaart verwijderde
entities en devices nog 30 dagen, en de historie en statistieken blijven in de database staan, gekoppeld aan de
entity_id. Deze module maakt de entities van dezelfde site opnieuw aan met hun oude entity_id en instellingen, zodat de
historie doorloopt, en neemt de instellingen van de gebruiker op de devices over.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, OLD_DOMAIN

_LOGGER = logging.getLogger(__name__)


def _is_free(hass: HomeAssistant, registry: er.EntityRegistry, entity_id: str) -> bool:
    return registry.async_get(entity_id) is None and hass.states.async_available(entity_id)


@callback
def async_restore_entities(hass: HomeAssistant, entry: ConfigEntry, site_id: int) -> int:
    """Zet de verwijderde entities van de oude integratie voor deze site terug; geeft het aantal terug.

    Home Assistant herstelt een verwijderde entity zelf als ze op hetzelfde platform terugkomt: met dezelfde entity_id,
    hetzelfde registry-ID en alle instellingen van de gebruiker. Daarna verhuist ze naar dit platform, zoals bij de
    migratie. Entities waarvan de oude entity_id nog vrij is, gaan eerst, zodat een entity die moet uitwijken nooit de
    entity_id (en daarmee de historie) van een andere entity van de vorige installatie krijgt.
    """
    registry = er.async_get(hass)
    prefix = f"{site_id}_"
    candidates = [
        (domain, unique_id, deleted.entity_id)
        for (domain, platform, unique_id), deleted in registry.deleted_entities.items()
        if platform == OLD_DOMAIN
        and unique_id.startswith(prefix)
        # Bestaat hij al onder dit domein (of als verwijderd item daarvan, dat herstelt HA zelf), dan niets doen
        and not registry.async_get_entity_id(domain, DOMAIN, unique_id)
        and (domain, DOMAIN, unique_id) not in registry.deleted_entities
    ]
    candidates.sort(key=lambda c: not _is_free(hass, registry, c[2]))
    for domain, unique_id, old_entity_id in candidates:
        entity = registry.async_get_or_create(domain, OLD_DOMAIN, unique_id)
        registry.async_update_entity_platform(entity.entity_id, DOMAIN, new_config_entry_id=entry.entry_id)
        if entity.entity_id != old_entity_id:
            _LOGGER.warning(
                "%s is bezet; de entity van de vorige installatie heet nu %s en begint zonder historie",
                old_entity_id,
                entity.entity_id,
            )
    if candidates:
        _LOGGER.info("%d entities van de vorige installatie (%s) hersteld", len(candidates), OLD_DOMAIN)
    return len(candidates)


@callback
def async_restore_devices(hass: HomeAssistant, entry: ConfigEntry) -> int:
    """Neem de naam, het gebied, de labels en het uitzetten door de gebruiker over van de verwijderde oude devices."""
    registry = dr.async_get(hass)
    try:
        # Verouderd in HA en aangekondigd als verwijderd in 2027.9; dan alleen de devicenamen niet herstellen
        deleted_devices = registry.deleted_devices
    except AttributeError:
        _LOGGER.debug("Verwijderde devices niet beschikbaar; namen en gebieden van devices worden niet hersteld")
        return 0
    deleted_by_value = {
        value: deleted for deleted in deleted_devices.values() for domain, value in deleted.identifiers if domain == OLD_DOMAIN
    }
    changed = 0
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        deleted = next((deleted_by_value[v] for d, v in device.identifiers if d == DOMAIN and v in deleted_by_value), None)
        if deleted is None:
            continue
        changes: dict[str, Any] = {}
        if device.name_by_user is None and deleted.name_by_user:
            changes["name_by_user"] = deleted.name_by_user
        if device.area_id is None and deleted.area_id:
            changes["area_id"] = deleted.area_id
        if not device.labels and deleted.labels:
            changes["labels"] = set(deleted.labels)
        if device.disabled_by is None and deleted.disabled_by is dr.DeviceEntryDisabler.USER:
            changes["disabled_by"] = dr.DeviceEntryDisabler.USER
        if changes:
            registry.async_update_device(device.id, **changes)
            changed += 1
    return changed
