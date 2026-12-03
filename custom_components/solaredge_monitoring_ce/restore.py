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


def _kept(value: Any, *dropped: Any) -> Any:
    """Waarde uit het verwijderde item, behalve onbekend (oude opslag) of de genoemde waarden."""
    return None if not isinstance(value, (er.RegistryEntryDisabler, er.RegistryEntryHider)) or value in dropped else value


@callback
def async_restore_entities(hass: HomeAssistant, entry: ConfigEntry, site_id: int) -> int:
    """Maak de verwijderde entities van de oude integratie voor deze site opnieuw aan; geeft het aantal terug."""
    registry = er.async_get(hass)
    prefix = f"{site_id}_"
    restored = 0
    for (domain, platform, unique_id), deleted in list(registry.deleted_entities.items()):
        if platform != OLD_DOMAIN or not unique_id.startswith(prefix):
            continue
        # Bestaat hij al onder het nieuwe domein (of als verwijderd item daarvan, dat herstelt HA zelf), dan niets doen
        if registry.async_get_entity_id(domain, DOMAIN, unique_id) or (domain, DOMAIN, unique_id) in registry.deleted_entities:
            continue
        entity = registry.async_get_or_create(
            domain,
            DOMAIN,
            unique_id,
            config_entry=entry,
            suggested_object_id=deleted.entity_id.split(".", 1)[1],
            disabled_by=_kept(deleted.disabled_by, er.RegistryEntryDisabler.CONFIG_ENTRY),
            hidden_by=_kept(deleted.hidden_by),
        )
        if entity.entity_id != deleted.entity_id:
            _LOGGER.warning(
                "%s is bezet; de entity van de vorige installatie heet nu %s en begint zonder historie",
                deleted.entity_id,
                entity.entity_id,
            )
        registry.async_update_entity(
            entity.entity_id,
            aliases=list(deleted.aliases),
            area_id=deleted.area_id,
            categories=dict(deleted.categories),
            device_class=deleted.device_class,
            icon=deleted.icon,
            labels=set(deleted.labels),
            name=deleted.name,
        )
        if isinstance(deleted.options, dict):
            for option_domain, options in deleted.options.items():
                registry.async_update_entity_options(entity.entity_id, option_domain, dict(options))
        restored += 1
    if restored:
        _LOGGER.info("%d entities van de vorige installatie (%s) hersteld", restored, OLD_DOMAIN)
    return restored


@callback
def async_restore_devices(hass: HomeAssistant, entry: ConfigEntry) -> int:
    """Neem de naam, het gebied, de labels en het uitzetten door de gebruiker over van de verwijderde oude devices."""
    registry = dr.async_get(hass)
    deleted_by_value = {
        value: deleted
        for deleted in registry.deleted_devices.values()
        for domain, value in deleted.identifiers
        if domain == OLD_DOMAIN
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
