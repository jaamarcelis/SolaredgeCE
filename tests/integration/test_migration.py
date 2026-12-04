"""Overzetten van een installatie van de oude integratie (``solaredge_monitoring``) naar deze."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import entity_sources
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    MockPlatform,
    mock_config_flow,
    mock_integration,
    mock_platform,
)

from custom_components.solaredge_monitoring_ce.const import CONF_MIGRATE_FROM, CONF_SITE_ID, DOMAIN, OLD_DOMAIN
from tests.fake_session import FakeSession
from tests.helpers import SITE_ID
from tests.integration.conftest import build_session, site_responses

LIMITS = {"limits": {"OPTIMIZER/energy/fine": {"max_range_days": 7, "max_age_days": 30, "learned": True, "message": "x"}}}


def entry_data(config_entry: MockConfigEntry) -> dict[str, Any]:
    return dict(config_entry.data)


def old_entry(data: dict[str, Any], **kwargs: Any) -> MockConfigEntry:
    """Installatie van de oude integratie, met dezelfde data als de nieuwe."""
    return MockConfigEntry(
        **{
            "domain": OLD_DOMAIN,
            "title": "Testsite",
            "unique_id": str(SITE_ID),
            "data": data,
            "options": {"live_interval": 30},
            **kwargs,
        }
    )


def new_entry(data: dict[str, Any], migrate_from: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, title="Testsite", unique_id=str(SITE_ID), data={**data, CONF_MIGRATE_FROM: migrate_from}
    )


@dataclass
class OldRegistry:
    site_device: str
    inverter_device: str
    lifetime: str
    power: str


def seed_old_registry(hass: HomeAssistant, old: MockConfigEntry) -> OldRegistry:
    """Devices en entities zoals de oude integratie ze heeft achtergelaten."""
    devices = dr.async_get(hass)
    site = devices.async_get_or_create(
        config_entry_id=old.entry_id, identifiers={(OLD_DOMAIN, f"site_{SITE_ID}")}, name="Testsite"
    )
    devices.async_update_device(site.id, name_by_user="Mijn dak")
    inverter = devices.async_get_or_create(
        config_entry_id=old.entry_id,
        identifiers={(OLD_DOMAIN, "ABCD1234-EF")},
        name="Omvormer",
        via_device_id=site.id,
    )
    entities = er.async_get(hass)
    lifetime = entities.async_get_or_create(
        "sensor", OLD_DOMAIN, f"{SITE_ID}_site_energy_lifetime", config_entry=old, device_id=site.id
    )
    power = entities.async_get_or_create(
        "sensor",
        OLD_DOMAIN,
        f"{SITE_ID}_site_current_power",
        config_entry=old,
        device_id=site.id,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    return OldRegistry(site.id, inverter.id, lifetime.entity_id, power.entity_id)


async def setup(hass: HomeAssistant, entry: MockConfigEntry, session: FakeSession) -> None:
    entry.add_to_hass(hass)
    with patch("custom_components.solaredge_monitoring_ce.async_create_clientsession", return_value=session):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


async def test_migration_moves_registry_and_removes_old_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession
) -> None:
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    await hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)  # zoals de flow doet
    new = new_entry(entry_data(config_entry), old.entry_id)
    await setup(hass, new, api_session)

    assert new.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    assert CONF_MIGRATE_FROM not in new.data

    entities = er.async_get(hass)
    lifetime = entities.async_get(ids.lifetime)
    assert lifetime.platform == DOMAIN
    assert lifetime.config_entry_id == new.entry_id
    assert lifetime.disabled_by is None
    assert lifetime.device_id == ids.site_device
    assert entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime") == ids.lifetime
    assert hass.states.get(ids.lifetime) is not None
    assert entities.async_get(ids.power).disabled_by is er.RegistryEntryDisabler.USER
    assert entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_current_power") == ids.power
    assert not [e for e in entities.entities.values() if e.platform == OLD_DOMAIN]

    devices = dr.async_get(hass)
    site = devices.async_get(ids.site_device)
    assert site.identifiers == {(DOMAIN, f"site_{SITE_ID}")}
    assert site.config_entry_id == new.entry_id
    assert site.disabled_by is None
    assert site.name_by_user == "Mijn dak"
    assert devices.async_get(ids.inverter_device).via_device_id == ids.site_device


async def test_migration_runs_when_solaredge_unreachable(
    hass: HomeAssistant, config_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    old_key = f"{OLD_DOMAIN}.history_limits.{old.entry_id}"
    hass_storage[old_key] = {"version": 1, "minor_version": 1, "key": old_key, "data": LIMITS}
    new = new_entry(entry_data(config_entry), old.entry_id)
    session = build_session(site_responses(), errors={r"cni/ui-api/sites/": (500, {"error": "Internal"})})
    await setup(hass, new, session)

    assert new.state is ConfigEntryState.SETUP_RETRY
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    assert er.async_get(hass).async_get(ids.lifetime).platform == DOMAIN
    assert CONF_MIGRATE_FROM not in new.data
    assert hass_storage[f"{DOMAIN}.history_limits.{new.entry_id}"]["data"] == LIMITS
    assert old_key not in hass_storage


async def test_failed_migration_keeps_old_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession
) -> None:
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    entity_sources(hass)[ids.lifetime] = {"domain": OLD_DOMAIN, "custom_component": True}  # alsof de oude nog draait
    new = new_entry(entry_data(config_entry), old.entry_id)
    await setup(hass, new, api_session)

    assert new.state is ConfigEntryState.SETUP_ERROR
    assert hass.config_entries.async_get_entry(old.entry_id) is not None
    assert new.data[CONF_MIGRATE_FROM] == old.entry_id
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime") is None


async def test_setup_without_marker_is_unchanged(
    hass: HomeAssistant, config_entry: MockConfigEntry, api_session: FakeSession
) -> None:
    await setup(hass, config_entry, api_session)
    assert config_entry.state is ConfigEntryState.LOADED


# --- Aanbieden in de config flow -------------------------------------------------------------------


async def start(hass: HomeAssistant) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def configure(hass: HomeAssistant, result: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_flow_without_old_entry_shows_login(hass: HomeAssistant, patch_session: FakeSession) -> None:
    result = await start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "login"


async def test_ignored_old_entry_not_offered(
    hass: HomeAssistant, config_entry: MockConfigEntry, patch_session: FakeSession
) -> None:
    old_entry(entry_data(config_entry), source=config_entries.SOURCE_IGNORE).add_to_hass(hass)
    assert (await start(hass))["step_id"] == "login"


async def test_migrate_via_flow(hass: HomeAssistant, config_entry: MockConfigEntry, patch_session: FakeSession) -> None:
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)

    result = await start(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["migrate", "login"]
    result = await configure(hass, result, {"next_step_id": "migrate"})
    assert result["step_id"] == "migrate_confirm"
    assert result["description_placeholders"] == {"site": "Testsite"}
    result = await configure(hass, result, {})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    new = result["result"]
    assert new.unique_id == str(SITE_ID)
    assert new.title == "Testsite"
    assert new.options == {"live_interval": 30}
    assert new.data["password"] == "geheim"
    assert new.data["tokens"] == config_entry.data["tokens"]
    assert CONF_MIGRATE_FROM not in new.data
    assert new.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    assert er.async_get(hass).async_get(ids.lifetime).config_entry_id == new.entry_id


async def test_migrate_replaces_existing_new_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, patch_session: FakeSession
) -> None:
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entities = er.async_get(hass)
    duplicate = entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime")
    assert duplicate
    assert duplicate != ids.lifetime

    result = await configure(hass, await start(hass), {"next_step_id": "migrate"})
    assert result["step_id"] == "migrate_replace"
    assert result["description_placeholders"] == {"site": "Testsite"}
    result = await configure(hass, result, {})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.config_entries.async_get_entry(config_entry.entry_id) is None
    assert entities.async_get(duplicate) is None
    assert entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime") == ids.lifetime
    assert result["result"].state is ConfigEntryState.LOADED


async def test_migrate_choose_site_when_multiple(
    hass: HomeAssistant, config_entry: MockConfigEntry, patch_session: FakeSession
) -> None:
    first = old_entry(entry_data(config_entry))
    first.add_to_hass(hass)
    second = old_entry({**entry_data(config_entry), CONF_SITE_ID: 2}, title="Schuur", unique_id="2")
    second.add_to_hass(hass)

    result = await configure(hass, await start(hass), {"next_step_id": "migrate"})
    assert result["step_id"] == "migrate"
    with patch("custom_components.solaredge_monitoring_ce.async_setup_entry", return_value=True):
        result = await configure(hass, result, {"old_entry": second.entry_id})
        assert result["step_id"] == "migrate_confirm"
        assert result["description_placeholders"] == {"site": "Schuur"}
        result = await configure(hass, result, {})
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "2"
    assert result["result"].data[CONF_MIGRATE_FROM] == second.entry_id  # setup gepatcht, dus nog niet overgezet
    assert second.disabled_by is ConfigEntryDisabler.USER
    assert hass.config_entries.async_get_entry(first.entry_id).disabled_by is None


async def test_pending_migration_is_not_replaced(
    hass: HomeAssistant, config_entry: MockConfigEntry, patch_session: FakeSession
) -> None:
    """Een eerder vastgelopen overzetting wordt opnieuw geprobeerd, niet als dubbele installatie verwijderd."""
    old = old_entry(entry_data(config_entry), disabled_by=ConfigEntryDisabler.USER)
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    pending = new_entry(entry_data(config_entry), old.entry_id)
    pending.add_to_hass(hass)

    result = await configure(hass, await start(hass), {"next_step_id": "migrate"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "migration_pending"
    assert result["description_placeholders"] == {"site": "Testsite"}
    assert hass.config_entries.async_get_entry(pending.entry_id) is not None
    assert er.async_get(hass).async_get(ids.lifetime).config_entry_id == pending.entry_id  # opnieuw geprobeerd


def mock_old_integration(hass: HomeAssistant) -> None:
    """De oude integratie zoals ze echt draait: een sensor met dezelfde unique_id en hetzelfde device."""

    class OldSensor(SensorEntity):
        _attr_unique_id = f"{SITE_ID}_site_energy_lifetime"
        _attr_native_value = 1.0
        _attr_device_info = DeviceInfo(identifiers={(OLD_DOMAIN, f"site_{SITE_ID}")})

    async def setup_platform(hass: HomeAssistant, entry: Any, async_add_entities: Any) -> None:
        async_add_entities([OldSensor()])

    async def setup_entry(hass: HomeAssistant, entry: Any) -> bool:
        await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
        return True

    async def unload_entry(hass: HomeAssistant, entry: Any) -> bool:
        return await hass.config_entries.async_unload_platforms(entry, ["sensor"])

    mock_integration(hass, MockModule(OLD_DOMAIN, async_setup_entry=setup_entry, async_unload_entry=unload_entry))
    mock_platform(hass, f"{OLD_DOMAIN}.sensor", MockPlatform(async_setup_entry=setup_platform))
    mock_platform(hass, f"{OLD_DOMAIN}.config_flow", None)


async def test_migrate_while_old_integration_is_running(
    hass: HomeAssistant, config_entry: MockConfigEntry, patch_session: FakeSession
) -> None:
    mock_old_integration(hass)
    old = old_entry(entry_data(config_entry))
    old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    with mock_config_flow(OLD_DOMAIN, config_entries.ConfigFlow):
        assert await hass.config_entries.async_setup(old.entry_id)
        await hass.async_block_till_done()
        assert old.state is ConfigEntryState.LOADED
        assert ids.lifetime in entity_sources(hass)

        result = await configure(hass, await start(hass), {"next_step_id": "migrate"})
        result = await configure(hass, result, {})
        await hass.async_block_till_done()

    new = result["result"]
    assert new.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    entities = er.async_get(hass)
    assert entities.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime") == ids.lifetime
    assert entities.async_get_entity_id("sensor", OLD_DOMAIN, f"{SITE_ID}_site_energy_lifetime") is None
    assert hass.states.get(ids.lifetime) is not None
