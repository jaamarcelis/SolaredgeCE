"""Herstel na een verwijderde installatie van de oude integratie (verwijderd via de Marketplace of handmatig)."""

from __future__ import annotations

from unittest.mock import PropertyMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.solaredge_monitoring_ce.const import DOMAIN, OLD_DOMAIN
from tests.fake_session import FakeSession
from tests.helpers import SITE_ID
from tests.integration.test_migration import OldRegistry, entry_data, old_entry, seed_old_registry, setup

LIFETIME = f"{SITE_ID}_site_energy_lifetime"


async def remove_old_installation(hass: HomeAssistant, config_entry: MockConfigEntry) -> tuple[OldRegistry, str, str]:
    """Oude installatie met aangepaste entities, daarna verwijderd. Geeft ook het gebied en het label terug."""
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    area = ar.async_get(hass).async_create("Dak").id
    label = lr.async_get(hass).async_create("Zon").label_id
    entities = er.async_get(hass)
    entities.async_update_entity(
        ids.lifetime, name="Totaal opgewekt", area_id=area, labels={label}, hidden_by=er.RegistryEntryHider.USER
    )
    entities.async_get_or_create(
        "sensor", OLD_DOMAIN, f"{SITE_ID}_site_sunrise", config_entry=old, disabled_by=er.RegistryEntryDisabler.INTEGRATION
    )
    await hass.config_entries.async_remove(old.entry_id)
    await hass.async_block_till_done()
    assert entities.async_get(ids.lifetime) is None
    return ids, area, label


async def test_restore_from_deleted_old_entities(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession
) -> None:
    ids, area, label = await remove_old_installation(hass, config_entry)
    deleted = er.async_get(hass).deleted_entities[("sensor", OLD_DOMAIN, LIFETIME)]

    await setup(hass, config_entry, api_session)
    assert config_entry.state is ConfigEntryState.LOADED

    entities = er.async_get(hass)
    assert entities.async_get_entity_id("sensor", DOMAIN, LIFETIME) == ids.lifetime
    lifetime = entities.async_get(ids.lifetime)
    assert lifetime.config_entry_id == config_entry.entry_id
    assert lifetime.id == deleted.id  # zelfde registry-ID, dus automatiseringen op entity-niveau blijven werken
    assert lifetime.created_at == deleted.created_at
    assert lifetime.name == "Totaal opgewekt"
    assert lifetime.area_id == area
    assert lifetime.labels == {label}
    assert lifetime.hidden_by is er.RegistryEntryHider.USER
    assert hass.states.get(ids.lifetime) is not None
    assert entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_current_power") == ids.power
    assert entities.async_get(ids.power).disabled_by is er.RegistryEntryDisabler.USER
    sunrise = entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_sunrise")
    assert entities.async_get(sunrise).disabled_by is er.RegistryEntryDisabler.INTEGRATION

    site = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"site_{SITE_ID}"), config_entry.entry_id)
    assert site.name_by_user == "Mijn dak"

    # Een tweede start verandert niets
    with patch("custom_components.solaredge_monitoring_ce.async_create_clientsession", return_value=api_session):
        assert await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done()
    assert entities.async_get_entity_id("sensor", DOMAIN, LIFETIME) == ids.lifetime
    assert entities.async_get(ids.lifetime).name == "Totaal opgewekt"


async def test_restore_only_this_site(hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession) -> None:
    other = old_entry(entry_data(config_entry), unique_id="999", title="Elders")
    other.add_to_hass(hass)
    stranger = er.async_get(hass).async_get_or_create("sensor", OLD_DOMAIN, "999_site_energy_lifetime", config_entry=other)
    await hass.config_entries.async_remove(other.entry_id)
    await hass.async_block_till_done()

    await setup(hass, config_entry, api_session)

    entities = er.async_get(hass)
    assert entities.async_get_entity_id("sensor", DOMAIN, "999_site_energy_lifetime") is None
    assert entities.async_get(stranger.entity_id) is None


async def test_restore_skips_taken_entity_id(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession
) -> None:
    ids, _, _ = await remove_old_installation(hass, config_entry)
    entities = er.async_get(hass)
    squatter = entities.async_get_or_create("sensor", "other", "x", suggested_object_id=ids.lifetime.split(".", 1)[1])
    assert squatter.entity_id == ids.lifetime

    await setup(hass, config_entry, api_session)

    restored = entities.async_get_entity_id("sensor", DOMAIN, LIFETIME)
    assert restored is not None
    assert restored != ids.lifetime
    assert entities.async_get(ids.lifetime).platform == "other"


async def test_restore_collision_does_not_take_other_entity_history(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession
) -> None:
    """Is de id van A bezet, dan mag A niet de id (en daarmee de historie) van B krijgen."""
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    entities = er.async_get(hass)
    a = entities.async_get_or_create("sensor", OLD_DOMAIN, LIFETIME, config_entry=old, suggested_object_id="x")
    b = entities.async_get_or_create(
        "sensor", OLD_DOMAIN, f"{SITE_ID}_site_energy_today", config_entry=old, suggested_object_id="x"
    )
    assert (a.entity_id, b.entity_id) == ("sensor.x", "sensor.x_2")
    await hass.config_entries.async_remove(old.entry_id)
    await hass.async_block_till_done()
    entities.async_get_or_create("sensor", "other", "squatter", suggested_object_id="x")

    await setup(hass, config_entry, api_session)

    assert entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_today") == "sensor.x_2"
    assert entities.async_get_entity_id("sensor", DOMAIN, LIFETIME) not in ("sensor.x", "sensor.x_2")


async def test_restore_without_deleted_devices_api(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession
) -> None:
    """Verdwijnt ``deleted_devices`` uit HA (aangekondigd voor 2027.9), dan worden de entities toch hersteld."""
    ids, _, _ = await remove_old_installation(hass, config_entry)
    with patch.object(dr.DeviceRegistry, "deleted_devices", new_callable=PropertyMock, side_effect=AttributeError):
        await setup(hass, config_entry, api_session)

    assert config_entry.state is ConfigEntryState.LOADED
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, LIFETIME) == ids.lifetime
