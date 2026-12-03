# Migratie van `solaredge_monitoring` naar `solaredge_monitoring_ce`

## Doel en waarom

Het domein is hernoemd naar `solaredge_monitoring_ce`. Home Assistant ziet dat als een nieuwe integratie. Wie de oude
versie draait, moet kunnen overstappen zonder sensoren, devices, entity_id's, opgebouwde historie (states en
langetermijnstatistieken), instellingen of login kwijt te raken.

- **Doel:** bij het toevoegen van de nieuwe integratie een bestaande oude installatie herkennen en aanbieden die over te
  zetten. Automatiseringen, dashboards en de energiedashboard-koppelingen blijven werken, omdat de entity_id's gelijk
  blijven.
- **Geen doel:** het samenvoegen van de historie van een nieuwe installatie die al naast de oude draait (optie B).
- **Anti-doel:** oude historie mag nooit verloren gaan of beschadigd raken. Gaat er iets mis, dan blijft de oude
  installatie bestaan.

## Aanpakken

- **A. Overzetten als de nieuwe installatie nog niet bestaat (gekozen).** Bestaat er voor dezelfde site al een nieuwe
  installatie, dan vraagt de migratie toestemming om die eerst te verwijderen. De korte historie van de `_2`-sensoren
  gaat daarbij verloren.
- **B. Beide samenvoegen**, inclusief de statistieken van de `_2`-sensoren. Afgevallen: veel complexer, en een fout raakt
  de oude historie.

## Hoe het werkt

Home Assistant koppelt historie aan de entity_id. De migratie verplaatst de bestaande registry-items naar het nieuwe
domein en laat de entity_id's ongemoeid, zodat de historie vanzelf meegaat. Er wordt niets gekopieerd in de recorder.

**Aanbieden (config flow).** Bij *Integratie toevoegen* kijkt de flow naar config entries van `solaredge_monitoring`.
Staat er minstens één, dan krijgt de gebruiker een menu: *Bestaande installatie overzetten* of *Nieuwe installatie
(inloggen)*. Bij overzetten kiest de gebruiker de site, als er meer dan één is. Een bevestigingsscherm legt uit wat er
gebeurt en noemt de nieuwe installatie die verwijderd wordt, als die bestaat. Zijn er meerdere oude installaties, dan
start de gebruiker de flow per site opnieuw.

**Bij bevestigen, in de flow:**
1. Bestaat er al een `solaredge_monitoring_ce`-installatie voor de site, dan wordt die verwijderd (met haar
   `_2`-entities en devices).
2. De oude installatie wordt uitgeschakeld (`disabled_by=user`). Daarmee wordt ze gestopt en blijft ze ook na een
   herstart uit, zodat haar entities niet geladen zijn.
3. De nieuwe installatie wordt aangemaakt met dezelfde titel, site (unique_id), login, tokens en opties als de oude,
   plus de markering `migrate_from: <oude entry_id>` in `data`.

**Bij de eerste start van de nieuwe installatie** (`async_setup_entry`, vóór het ophalen bij SolarEdge, zodat het
ook lukt als SolarEdge onbereikbaar is):
1. Devices van de oude installatie: identifiers van `solaredge_monitoring` naar `solaredge_monitoring_ce`, eerst de
   nieuwe installatie koppelen en daarna de oude loskoppelen. De device-ID's blijven gelijk, en daarmee ook de
   `via_device`-relaties en de door de gebruiker gegeven namen.
2. Entities van de oude installatie: met `async_update_entity_platform` naar het nieuwe platform en de nieuwe installatie,
   met dezelfde unique_id en hetzelfde device. Dezelfde entity_id, dus dezelfde historie en statistieken.
3. De geleerde historielimieten (`.storage/solaredge_monitoring.history_limits.<oud>`) worden overgezet naar de sleutel
   van de nieuwe installatie.
4. De oude installatie wordt verwijderd. Ze heeft dan geen devices en entities meer, en het verwijderen werkt ook als de
   oude code al weg is.
5. De markering `migrate_from` wordt uit `data` gehaald.

Faalt een stap, dan wordt dat gelogd en blijft de markering staan, zodat de volgende start het opnieuw probeert. Elke stap
slaat over wat al is overgezet.

**Afronding.** Het bevestigingsscherm en de README zeggen dat de oude map `custom_components/solaredge_monitoring` daarna
via HACS verwijderd kan worden.

## Mijn keuzes (te controleren)

- Het aanbod zit in de config flow en niet in een Repairs-melding. Zolang de nieuwe integratie geen installatie heeft,
  laadt Home Assistant haar niet, dus kan ze ook niets melden.
- Het eigenlijke overzetten gebeurt bij de eerste start van de nieuwe installatie en niet in de flow. Entities en
  devices kunnen alleen gekoppeld worden aan een installatie die al bestaat.
- Uitschakelen in plaats van alleen stoppen, zodat een herstart tussendoor de oude installatie niet opnieuw laadt.
- Teksten in en/nl, zoals de bestaande vertalingen.

## Testen

Integratietests met een `MockConfigEntry` voor het oude domein en registry-items op het oude platform:
- overzetten zonder bestaande nieuwe installatie: entity_id's gelijk, platform en config entry nieuw, device-identifiers
  hernoemd, device-ID's gelijk, oude installatie weg, opties en login overgenomen, markering weg;
- overzetten terwijl er al een nieuwe installatie voor de site bestaat: die wordt eerst verwijderd;
- de nieuwe start terwijl SolarEdge onbereikbaar is: de migratie is toch gedaan;
- zonder oude installatie: de flow gaat direct naar inloggen, zoals nu.

## Aanvulling: herstellen nadat de oude installatie verwijderd is (optie A)

**Waarom.** De Marketplace (HACS) wil de oude code pas verwijderen als de oude installatie weg is, en kan door de
domeinwijziging niet bijwerken. Gebruikers moeten de oude installatie dus verwijderen voordat ze de nieuwe versie kunnen
installeren, en dan heeft de migratie hierboven niets meer om over te zetten.

**Wat er na het verwijderen nog is** (HA 2026.10): de historie en statistieken staan in de database, gekoppeld aan de
entity_id. De entity registry bewaart verwijderde entities 30 dagen (`deleted_entities`): entity_id, unique_id, platform,
naam, icoon, gebied, labels, categorieën, aliassen, device class, opties, en of ze uitgezet of verborgen waren. De device
registry bewaart verwijderde devices 30 dagen (`deleted_devices`): identifiers, naam die de gebruiker gaf, gebied, labels
en of ze uitgezet waren. De login, de instellingen en de config entry-ID zijn weg.

**Aanpakken.** A (gekozen): herstellen uit de verwijderde registry-items. B (afgevallen): de nieuwe versie in een aparte
repository, zodat oud en nieuw naast elkaar kunnen staan. Afgevallen omdat elke gebruiker een andere repository moet
toevoegen en deze repository dan op het oude domein blijft steken.

**Hoe het werkt.** Bij elke start van een installatie, als er geen `migrate_from` is:
1. **Entities, vóór de platforms worden geladen.** Neem elke verwijderde entity met platform `solaredge_monitoring` en een
   unique_id die begint met `<site_id>_`. Sla haar over als er al een entity met platform `solaredge_monitoring_ce` en die
   unique_id bestaat, of als er een verwijderde bestaat (die herstelt HA zelf). Maak anders het registry-item aan met de oude
   entity_id als `suggested_object_id`, en neem over: of ze uitgezet of verborgen was (behalve `config_entry`), naam, icoon,
   gebied, labels, categorieën, aliassen, device class en opties. Is de oude entity_id intussen bezet, dan kiest HA een
   andere; die entity begint dan zonder historie (gelogd).
2. **Devices, nadat de integratie ze heeft aangemaakt.** Zoek bij elk device van de installatie een verwijderd device met
   dezelfde identifier-waarde onder `solaredge_monitoring`, en neem over: de naam die de gebruiker gaf, gebied, labels en
   uitgezet door de gebruiker. Dat laatste alleen bij een device dat nog niet zelf door de gebruiker is aangepast.

**Mijn keuzes (te controleren).**
- Het herstellen gebeurt automatisch, zonder vraag. Zonder herstel zou de nieuwe integratie dezelfde entities toch nieuw
  aanmaken, alleen zonder historie. Er is dus niets om tegen te kiezen.
- De geleerde historielimieten gaan niet mee: de verwijderde items onthouden de oude config entry-ID niet. De limieten
  worden vanzelf opnieuw geleerd.
- Tot 30 dagen na het verwijderen. Daarna heeft HA de verwijderde items opgeruimd en begint de integratie schoon.
- README en release notes: verwijder de oude installatie, verwijder de integratie in HACS, installeer de bèta, voeg de
  integratie toe en log in. Login en instellingen moet je opnieuw invullen; entities, namen en historie komen terug.
