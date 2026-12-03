# Herstel na verwijderde oude installatie: implementatieplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** na het verwijderen van de oude installatie (`solaredge_monitoring`) de entities en devices van dezelfde site uit
de verwijderde registry-items herstellen, met dezelfde entity_id's, zodat de historie doorloopt.

**Architecture:** `restore.py` met twee functies. De ene draait vóór het laden van de platforms en maakt de entities aan
uit `deleted_entities`. De andere draait na `async_register_devices` en neemt de gebruikersinstellingen van de devices over
uit `deleted_devices`. Beide worden aangeroepen vanuit `async_setup_entry`, als er geen `migrate_from` is.

**Tech Stack:** Home Assistant 2026.10, pytest-homeassistant-custom-component, ruff.

**Spec:** `docs/superpowers/specs/2026-12-03-migratie-oude-integratie-design.md`, sectie *Aanvulling: herstellen nadat
de oude installatie verwijderd is (optie A)*.

## Global Constraints

- Alleen verwijderde items met platform of identifier-domein `solaredge_monitoring` (`OLD_DOMAIN`), en voor entities een
  unique_id die begint met `f"{site_id}_"`.
- Nooit een bestaand registry-item van `solaredge_monitoring_ce` overschrijven, en geen verwijderd item van
  `solaredge_monitoring_ce` voor zijn (dat herstelt HA zelf).
- `disabled_by`/`hidden_by` overnemen, behalve `config_entry`.
- Tests in Docker: `MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/work" solaredge-ha-tests python -m pytest -q -p no:cacheprovider <pad>`.
- Ruff blijft schoon.

## Review Focus

1. **De oude entity_id is al bezet**, bijvoorbeeld door een handmatig aangemaakte entity. Er wordt niets overschreven: de
   entity krijgt een eigen id en er komt een logregel. Test: `test_restore_skips_taken_entity_id`.
2. **Verwijderde items van een andere site** worden niet gebruikt. Test: `test_restore_only_this_site`.
3. **Een tweede start herstelt niets dubbel**, en registry-items van CE die er al zijn blijven zoals ze zijn. Test: in
   `test_restore_from_deleted_old_entities` setup → unload → setup.
4. **Entities die standaard uit staan (`disabled_by=integration`) blijven uit**, en entities die de gebruiker aanzette
   blijven aan. Test: in `test_restore_from_deleted_old_entities`.
5. **De migratie met `migrate_from` blijft werken** (bestaande tests).

---

### Task 1: Herstel uit verwijderde registry-items

**Files:**
- Create: `custom_components/solaredge_monitoring_ce/restore.py`
- Modify: `custom_components/solaredge_monitoring_ce/__init__.py`
- Test: `tests/integration/test_restore.py`

**Interfaces:**
- `def async_restore_entities(hass: HomeAssistant, entry: ConfigEntry, site_id: int) -> int` (callback; aantal hersteld)
- `def async_restore_devices(hass: HomeAssistant, entry: ConfigEntry) -> int` (callback; aantal aangepast)
- In `async_setup_entry`: `async_restore_entities` direct na de migratiestap, als er geen `migrate_from` was.
  `async_restore_devices` direct na `async_register_devices`.

Testopzet: met de fixture `config_entry`, een `MockConfigEntry` van `OLD_DOMAIN` met registry-items (zoals
`seed_old_registry` in `test_migration.py`, en een entity met een eigen naam, gebied, label en `hidden_by=USER`), daarna
`await hass.config_entries.async_remove(old.entry_id)`. Daarna de nieuwe installatie opzetten met `api_session`.

- [ ] **Step 1: Tests schrijven**
  - `test_restore_from_deleted_old_entities`:
    - de entity_id van `"{SITE_ID}_site_energy_lifetime"` is gelijk aan de oude, op platform `DOMAIN`;
    - naam, gebied, labels en `hidden_by` zijn overgenomen;
    - de entity met `disabled_by=USER` blijft uit;
    - de site-device heeft `name_by_user="Mijn dak"`;
    - de state bestaat;
    - na unload en opnieuw opzetten is alles gelijk.
  - `test_restore_only_this_site`: een verwijderde entity met unique_id `"999_site_energy_lifetime"` wordt niet
    aangemaakt.
  - `test_restore_skips_taken_entity_id`: de oude entity_id is bezet door een registry-item van een ander platform
    (`"other"`). De nieuwe entity krijgt een andere entity_id en het andere item blijft ongewijzigd.
- [ ] **Step 2: Tests draaien.** Verwacht: FAIL (entity_id is nieuw gegenereerd, `name_by_user` ontbreekt).
- [ ] **Step 3: `restore.py` schrijven en aanroepen vanuit `async_setup_entry`.**
- [ ] **Step 4: De hele suite en ruff draaien.** Verwacht: alles groen.
- [ ] **Step 5: Commit** `Herstel entities en devices uit de verwijderde oude installatie`.

### Task 2: README, versie en release

**Files:** `README.md` (sectie *Overstappen van SolarEdge Monitoring*), `manifest.json` (`1.0.0-beta.3`)

- [ ] **Step 1:** De README-stappen worden:
  1. Verwijder de oude installatie, of laat de Marketplace dat doen bij het verwijderen.
  2. Verwijder de integratie in HACS.
  3. Installeer de bèta en herstart.
  4. Voeg de integratie toe en log in. Entities, namen en historie komen terug; login en instellingen vul je opnieuw in.

  Doe dit binnen 30 dagen. De route *Bestaande installatie overzetten* blijft genoemd voor wie de oude installatie nog
  heeft.
- [ ] **Step 2:** Versie naar `1.0.0-beta.3`, commit, push. Daarna een pre-release `v1.0.0-beta.3` met release notes in
  dezelfde stijl als beta.2. Beta.2 verwijderen gebeurt alleen als de gebruiker dat vraagt.
