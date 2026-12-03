# Migratie van de oude integratie: implementatieplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** bij het toevoegen van `solaredge_monitoring_ce` een bestaande `solaredge_monitoring`-installatie herkennen en
overzetten, met behoud van entity_id's, devices, historie, instellingen en login.

**Architecture:** de config flow biedt het overzetten aan, schakelt de oude installatie uit en maakt de nieuwe aan met
de markering `migrate_from`. Bij de eerste start verplaatst `migration.py` de registry-items van de oude installatie naar
de nieuwe (zelfde entity_id's, dus de historie gaat mee) en verwijdert daarna de oude installatie.

**Tech Stack:** Home Assistant 2026.10 custom integration, pytest-homeassistant-custom-component, ruff.

**Spec:** `docs/superpowers/specs/2026-12-03-migratie-oude-integratie-design.md`

## Global Constraints

- Oud domein: `solaredge_monitoring`. Nieuw domein: `solaredge_monitoring_ce` (`DOMAIN`).
- Markering in `entry.data`: sleutel `migrate_from`, waarde de entry_id van de oude installatie.
- Historie wordt nooit gekopieerd of herschreven: alleen de registry-items verhuizen, en de entity_id's blijven gelijk.
- De oude installatie blijft bestaan tot alle entities en devices zijn verhuisd.
- Teksten in `strings.json`, `translations/en.json` en `translations/nl.json` (Nederlands in nl.json).
- `ruff check custom_components tests` en `ruff format --check custom_components tests` blijven schoon.
- Tests draaien in Docker (Home Assistant draait niet op Windows), vanuit de repo-root in Git Bash:
  `MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/work" solaredge-ha-tests python -m pytest -q -p no:cacheprovider <pad>`
  (eenmalig: `docker build -t solaredge-ha-tests -f tests/Dockerfile .`).

## Review Focus

1. **De oude code is nog geïnstalleerd en de oude installatie draait.** `async_update_entity_platform` weigert geladen
   entities. Het uitschakelen in de flow moet ze dus stoppen. Faalt het verplaatsen toch, dan mislukt de start, blijft de
   oude installatie bestaan en ontstaan er geen `_2`-entities. Test: `test_failed_migration_keeps_old_entry` (taak 1).
2. **Uitschakelen schakelt ook de entities en devices uit** (`disabled_by=config_entry`). Na het overzetten moeten die
   weer aan staan, terwijl entities die de gebruiker zelf uitzette uit blijven. Test: in
   `test_migration_moves_registry_and_removes_old_entry` (taak 1).
3. **Herstart tussen de flow en de eerste start.** De oude installatie blijft uitgeschakeld en de markering zorgt dat de
   migratie alsnog loopt. Test: `test_migration_runs_when_solaredge_unreachable` (taak 1), die met een vers aangemaakte
   entry met markering start.
4. **Twee sites in de oude integratie.** Er moet een keuze komen, en alleen de gekozen site wordt overgezet. Test:
   `test_migrate_choose_site_when_multiple` (taak 2).
5. **Een genegeerde oude entry** (`source=ignore`) wordt niet aangeboden. Test: `test_ignored_old_entry_not_offered`
   (taak 2).

---

### Task 1: Migratie bij de start van de nieuwe installatie

**Files:**
- Modify: `custom_components/solaredge_monitoring_ce/const.py` (constanten erbij)
- Create: `custom_components/solaredge_monitoring_ce/migration.py`
- Modify: `custom_components/solaredge_monitoring_ce/__init__.py` (`async_setup_entry`, als eerste stap)
- Test: `tests/integration/test_migration.py`

**Interfaces:**
- Produces in `const.py`: `OLD_DOMAIN: Final = "solaredge_monitoring"`, `CONF_MIGRATE_FROM: Final = "migrate_from"`.
- Produces in `migration.py`: `async def async_migrate_old_entry(hass: HomeAssistant, entry: ConfigEntry) -> None`.
  Doet niets zonder `CONF_MIGRATE_FROM` in `entry.data`. Gooit `MigrationError(HomeAssistantError)` als een stap faalt.
- `async_setup_entry` roept het aan vóór `create_client`/`async_discover`, en vertaalt `MigrationError` naar
  `ConfigEntryError` (geen automatische retry; een herstart of herlaad probeert opnieuw). Dit is mijn keuze in plaats van
  `ConfigEntryNotReady`, omdat een fout hier zelden vanzelf verdwijnt.

Testopzet (helpers in het testbestand): `old_entry(**kw) -> MockConfigEntry` met `domain=OLD_DOMAIN`, dezelfde `data`
als de fixture `config_entry`, `title="Testsite"`, `unique_id=str(SITE_ID)`, `options={"live_interval": 30}`.
`seed_old_registry(hass, old)` maakt:
- het site-device `(OLD_DOMAIN, f"site_{SITE_ID}")` met `name_by_user="Mijn dak"`;
- het omvormer-device `(OLD_DOMAIN, "ABCD1234-EF")` met `via_device` naar de site;
- de sensor `f"{SITE_ID}_site_energy_lifetime"` op het site-device;
- de sensor `f"{SITE_ID}_site_power"` op het site-device, met `disabled_by=USER`.

Het geeft de entity_id's en device-ID's terug.

- [ ] **Step 1: Write the failing tests**

```python
async def test_migration_moves_registry_and_removes_old_entry(hass, api_session):
    old = old_entry(); old.add_to_hass(hass)
    ids = seed_old_registry(hass, old)
    await hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)  # zoals de flow doet
    new = new_entry(migrate_from=old.entry_id)  # MockConfigEntry(DOMAIN, data={**DATA, "migrate_from": old.entry_id})
    await setup(hass, new, api_session)

    assert new.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    assert CONF_MIGRATE_FROM not in new.data
    ent = er.async_get(hass)
    lifetime = ent.async_get(ids.lifetime)
    assert lifetime.platform == DOMAIN and lifetime.config_entry_id == new.entry_id
    assert lifetime.disabled_by is None and lifetime.device_id == ids.site_device
    assert ent.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime") == ids.lifetime
    assert hass.states.get(ids.lifetime) is not None
    assert ent.async_get(ids.power).disabled_by is er.RegistryEntryDisabler.USER
    dev = dr.async_get(hass)
    site = dev.async_get(ids.site_device)
    assert site.identifiers == {(DOMAIN, f"site_{SITE_ID}")}
    assert site.config_entries == {new.entry_id} and site.disabled_by is None and site.name_by_user == "Mijn dak"
    assert dev.async_get(ids.inverter_device).via_device_id == ids.site_device
    assert not [e for e in er.async_entries_for_config_entry(ent, new.entry_id) if e.entity_id.endswith("_2")]

async def test_migration_runs_when_solaredge_unreachable(hass, hass_storage):
    old = old_entry(); old.add_to_hass(hass); ids = seed_old_registry(hass, old)
    hass_storage[f"{OLD_DOMAIN}.history_limits.{old.entry_id}"] = {"version": 1, "key": f"{OLD_DOMAIN}.history_limits.{old.entry_id}", "data": {"limits": {"x": {...}}}}
    new = new_entry(migrate_from=old.entry_id)
    session = build_session(site_responses(), errors={r"cni/ui-api/sites/": (500, {"error": "Internal"})})
    await setup(hass, new, session)  # setup() uit test_setup-stijl, zonder assert op True
    assert new.state is ConfigEntryState.SETUP_RETRY
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    assert er.async_get(hass).async_get(ids.lifetime).platform == DOMAIN
    assert CONF_MIGRATE_FROM not in new.data
    assert hass_storage[f"{DOMAIN}.history_limits.{new.entry_id}"]["data"] == {"limits": {"x": {...}}}
    assert f"{OLD_DOMAIN}.history_limits.{old.entry_id}" not in hass_storage

async def test_failed_migration_keeps_old_entry(hass, api_session):
    old = old_entry(); old.add_to_hass(hass); ids = seed_old_registry(hass, old)
    entity_sources(hass)[ids.lifetime] = {"domain": OLD_DOMAIN, "custom_component": True}  # alsof de oude nog draait
    new = new_entry(migrate_from=old.entry_id)
    await setup(hass, new, api_session)
    assert new.state is ConfigEntryState.SETUP_ERROR
    assert hass.config_entries.async_get_entry(old.entry_id) is not None
    assert new.data[CONF_MIGRATE_FROM] == old.entry_id
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime") is None

async def test_setup_without_marker_is_unchanged(hass, config_entry, api_session):
    await setup(hass, config_entry, api_session)
    assert config_entry.state is ConfigEntryState.LOADED
```

Vul `{...}` in met een geldige `Limit`-dict uit `history_limits.py`. De storage-wachttijd: roep
`await hass.async_block_till_done()` aan en gebruik `async_fire_time_changed` als `Store.async_save` uitgesteld schrijft.
Schrijft de implementatie met `async_save` direct, dan is dat niet nodig.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `… python -m pytest -q -p no:cacheprovider tests/integration/test_migration.py`
Expected: FAIL (ImportError op `OLD_DOMAIN`/`CONF_MIGRATE_FROM`)

- [ ] **Step 3: Implement `async_migrate_old_entry` in `migration.py` and call it in `async_setup_entry`**

Volgorde, en elke stap slaat over wat al gedaan is:
1. Devices met `old.entry_id` in `config_entries` krijgen
   `async_update_device(id, add_config_entry_id=new, new_identifiers={(DOMAIN if d == OLD_DOMAIN else d, v)})`,
   daarna `remove_config_entry_id=old`, en `disabled_by=None` als het `DeviceEntryDisabler.CONFIG_ENTRY` was.
2. Entities van `old.entry_id`:
   `async_update_entity_platform(eid, DOMAIN, new_config_entry_id=new.entry_id)`, en daarna
   `async_update_entity(eid, disabled_by=None)` als het `RegistryEntryDisabler.CONFIG_ENTRY` was. Vang de `ValueError`
   (entity nog geladen) op en gooi `MigrationError`.
3. Store `f"{OLD_DOMAIN}.history_limits.{old_id}"` laden. Als er data is, opslaan onder de nieuwe sleutel (zelfde
   `STORAGE_VERSION` als `history_limits.py`) en de oude store verwijderen (`async_remove`). Dit gebeurt ook als de oude
   entry al weg is.
4. `await hass.config_entries.async_remove(old_id)` als de oude entry nog bestaat.
5. `async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != CONF_MIGRATE_FROM})`.

Log aan het begin en eind op info-niveau: de oude entry, het aantal devices en het aantal entities.

- [ ] **Step 4: Run the tests to verify they pass, plus the whole suite and ruff**

Run: `… python -m pytest -q -p no:cacheprovider` en `… ruff check custom_components tests && ruff format --check custom_components tests`
Expected: alles slaagt.

- [ ] **Step 5: Commit**

`git commit -m "Migratie: registry van de oude integratie overzetten bij de eerste start"`

---

### Task 2: Overzetten aanbieden in de config flow

**Files:**
- Modify: `custom_components/solaredge_monitoring_ce/config_flow.py`
- Modify: `custom_components/solaredge_monitoring_ce/strings.json`, `translations/en.json`, `translations/nl.json`
- Test: `tests/integration/test_migration.py` (flowtests erbij), `tests/integration/test_config_flow.py` (step_id)

**Interfaces:**
- Consumes: `OLD_DOMAIN`, `CONF_MIGRATE_FROM` uit `const.py` (taak 1).
- Flowstappen:
  - `user`: is er een oude entry met `source != SOURCE_IGNORE`, dan `async_show_menu(step_id="user", menu_options=["migrate", "login"])`, anders direct `async_step_login()`.
  - `login`: het huidige inlogformulier. Het verhuist van `step_id="user"` naar `"login"`; de logica blijft gelijk.
  - `migrate`: met één oude entry direct door. Met meer: een formulier met veld `old_entry` (SelectSelector, waarde
    entry_id, label `f"{title} ({site_id})"`).
  - Na de keuze: `unique_id = old.unique_id or str(old.data[CONF_SITE_ID])` en `await self.async_set_unique_id(unique_id)`.
    Bestaat er al een entry van `DOMAIN` met die unique_id, dan stap `migrate_replace`, anders `migrate_confirm`. Beide
    zijn een leeg formulier met placeholder `{site}` = de titel van de oude entry.
  - Bij bevestigen:
    1. eventueel `await self.hass.config_entries.async_remove(bestaande.entry_id)`;
    2. `await self.hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)`;
    3. `return self.async_create_entry(title=old.title, data={**old.data, CONF_MIGRATE_FROM: old.entry_id}, options=dict(old.options))`.

Teksten (en; nl in dezelfde strekking):
- `user`: titel "SolarEdge Monitoring CE", beschrijving "An installation of the previous integration (SolarEdge
  Monitoring) was found.", menu_options `migrate` "Take over the existing installation (keeps entities and history)" en
  `login` "New installation (log in)".
- `migrate`: "Choose the site to take over."
- `migrate_confirm`: "{site} is moved to SolarEdge Monitoring CE. Entities, devices, history, settings and login are kept;
  the old installation is disabled and then removed. Afterwards you can remove the old integration (SolarEdge Monitoring)
  in HACS."
- `migrate_replace`: zoals `migrate_confirm`, met vooraan: "SolarEdge Monitoring CE is already set up for {site}. That
  installation is removed first, including the history of its own sensors."

- [ ] **Step 1: Write the failing tests**

```python
async def test_flow_without_old_entry_shows_login(hass, patch_session):
    result = await start(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "login"

async def test_ignored_old_entry_not_offered(hass, patch_session):
    old_entry(source=config_entries.SOURCE_IGNORE).add_to_hass(hass)
    assert (await start(hass))["step_id"] == "login"

async def test_migrate_via_flow(hass, patch_session):
    old = old_entry(); old.add_to_hass(hass); ids = seed_old_registry(hass, old)
    result = await start(hass)
    assert result["type"] is FlowResultType.MENU and result["menu_options"] == ["migrate", "login"]
    result = await configure(hass, result, {"next_step_id": "migrate"})
    assert result["step_id"] == "migrate_confirm" and result["description_placeholders"] == {"site": "Testsite"}
    result = await configure(hass, result, {})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    new = result["result"]
    assert new.unique_id == str(SITE_ID) and new.options == {"live_interval": 30}
    assert new.data["password"] == "geheim" and CONF_MIGRATE_FROM not in new.data
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    assert er.async_get(hass).async_get(ids.lifetime).config_entry_id == new.entry_id

async def test_migrate_replaces_existing_new_entry(hass, patch_session, config_entry):
    old = old_entry(); old.add_to_hass(hass); ids = seed_old_registry(hass, old)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id); await hass.async_block_till_done()
    ent = er.async_get(hass)
    duplicate = ent.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime")
    assert duplicate and duplicate != ids.lifetime
    result = await configure(hass, await start(hass), {"next_step_id": "migrate"})
    assert result["step_id"] == "migrate_replace"
    result = await configure(hass, result, {}); await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(config_entry.entry_id) is None
    assert ent.async_get(duplicate) is None
    assert ent.async_get_entity_id("sensor", DOMAIN, f"{SITE_ID}_site_energy_lifetime") == ids.lifetime

async def test_migrate_choose_site_when_multiple(hass, patch_session):
    first = old_entry(); first.add_to_hass(hass)
    second = old_entry(title="Schuur", unique_id="2", data={**DATA, CONF_SITE_ID: 2}); second.add_to_hass(hass)
    result = await configure(hass, await start(hass), {"next_step_id": "migrate"})
    assert result["step_id"] == "migrate"
    result = await configure(hass, result, {"old_entry": second.entry_id})
    assert result["description_placeholders"] == {"site": "Schuur"}
    result = await configure(hass, result, {})
    assert result["result"].unique_id == "2"
    assert hass.config_entries.async_get_entry(first.entry_id) is not None
```

`configure(hass, result, data)` is een helper rond `hass.config_entries.flow.async_configure(result["flow_id"], data)`.
Neem `test_migrate_choose_site_when_multiple` op met een `patch(".async_setup_entry", return_value=True)` als site 2 niet
in de nep-API zit. Dan controleert de test alleen de flow.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `… pytest … tests/integration/test_migration.py tests/integration/test_config_flow.py`
Expected: FAIL (`step_id` is `user` in plaats van `login`, geen menu)

- [ ] **Step 3: Implement the flow steps and the texts**

In de drie JSON-bestanden: `config.step.user` → `config.step.login` (inhoud ongewijzigd), en een nieuwe `config.step.user`
(menu) plus `migrate`, `migrate_confirm` en `migrate_replace` met de teksten hierboven. Het veld `old_entry` heet in het
Engels "Site" en in het Nederlands "Site".

- [ ] **Step 4: Run the whole suite and ruff**

Expected: alles slaagt. De bestaande flowtests werken ongewijzigd: zonder oude entry toont `start()` het inlogformulier.
Een assert op `step_id == "user"` voor dat formulier wordt `"login"`.

- [ ] **Step 5: Commit**

`git commit -m "Config flow: bestaande installatie van de oude integratie overzetten"`

---

### Task 3: README

**Files:**
- Modify: `README.md` (onder *Installatie* een kop *Overstappen van SolarEdge Monitoring*)

- [ ] **Step 1: Schrijf de sectie**

Inhoud: installeer SolarEdge Monitoring CE via HACS, herstart, en kies bij *Integratie toevoegen → SolarEdge Monitoring
CE* de optie *Bestaande installatie overzetten*. Entities, entity_id's, historie, instellingen en login blijven behouden.
Verwijder daarna *SolarEdge Monitoring* in HACS en herstart. Had je de nieuwe integratie al toegevoegd, dan wordt die
installatie eerst verwijderd, inclusief de korte historie van de sensoren met `_2`.

- [ ] **Step 2: Commit**

`git commit -m "README: overstappen van de oude integratie"`
