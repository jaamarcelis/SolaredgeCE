# SolarEdge Monitoring CE voor Home Assistant

Custom integratie (HACS) die de data van **monitoring.solaredge.com** in Home Assistant brengt, via dezelfde API als de webapp. Je logt in met je gewone SolarEdge-account. Een API-key is niet nodig.

Ten opzichte van de officiële integratie `solaredge` (publieke API, max. 300 calls per dag) krijg je onder andere:

- **energie en live data per paneel/optimizer**
- **live energiestroom** (zon, huis, net, batterij)
- **omvormertelemetrie**: AC/DC-spanning, stroom, frequentie, temperatuur, cos φ, isolatieweerstand, … De metrics worden automatisch ontdekt per omvormertype.
- weer en weersverwachting op de locatie van de installatie, alerts, curtailment en milieuvoordelen

> ⚠️ **Ongedocumenteerde API.** SolarEdge kan deze API zonder aankondiging wijzigen; de site zit achter Cloudflare. Gebruik op eigen risico en controleer of de gebruiksvoorwaarden van SolarEdge dit toestaan.

## Installatie

1. **HACS** → ⋮ → *Custom repositories* → voeg `https://github.com/jaamarcelis/SolaredgeCE` toe met type *Integration*.
2. Installeer **SolarEdge Monitoring CE** en herstart Home Assistant.
3. **Instellingen → Apparaten & diensten → Integratie toevoegen → SolarEdge Monitoring CE**.
4. Log in met je e-mailadres en wachtwoord. Heb je tweestapsverificatie, dan vraagt HA daarna om de code. Heb je meerdere installaties, dan kies je er één (voeg de integratie per installatie toe).

Handmatig installeren kan ook: kopieer `custom_components/solaredge_monitoring_ce` naar `config/custom_components/`.

### Overstappen van een eerdere versie (SolarEdge Monitoring)
> ℹ️ Dit gaat alleen over eerdere versies van **deze** integratie: *SolarEdge Monitoring*, domein `solaredge_monitoring`, uit deze repository. Het gaat **niet** over de officiële SolarEdge-integratie van Home Assistant (domein `solaredge`). Die wordt niet overgezet of aangepast en kan gewoon naast deze integratie blijven staan.

Deze integratie heette eerder *SolarEdge Monitoring* (domein `solaredge_monitoring`). Door de nieuwe naam kan HACS niet rechtstreeks bijwerken, en HACS verwijdert de oude versie pas als de installatie ervan weg is. Zo stap je over zonder je historie kwijt te raken:

1. Verwijder de integratie in HACS (⋮ → *Verwijderen*). HACS vraagt of het de installatie van *SolarEdge Monitoring* mag verwijderen: dat is goed. Of verwijder die eerst zelf bij **Instellingen → Apparaten & diensten**.
2. Installeer de repository opnieuw in HACS, versie 1.0.0 of hoger. Herstart Home Assistant.
3. **Instellingen → Apparaten & diensten → Integratie toevoegen → SolarEdge Monitoring CE**, log in en kies je site.
4. De integratie zet de entities van de vorige installatie terug met dezelfde entity_id's. Daarmee lopen de historie en statistieken door, en blijven automatiseringen, dashboards en het energiedashboard werken die entities gebruiken. Ook de namen, gebieden, labels en verborgen of uitgezette entities en devices komen terug. Alleen de devices zelf zijn nieuw: automatiseringen en scripts die een device kiezen (device-triggers, -voorwaarden en -acties, of een device als doel) moet je opnieuw naar het device laten wijzen.

Had je SolarEdge Monitoring CE al naast de oude installatie staan (sensoren met `_2` achter de naam), gebruik dan eerst **Bestaande installatie overzetten** (zie hieronder) en verwijder pas daarna de integratie in HACS.

Doe dit binnen 30 dagen na het verwijderen: daarna ruimt Home Assistant de gegevens van verwijderde entities op. Je login en de instellingen van de integratie (intervallen, updatevenster) vul je opnieuw in.

Staat de installatie van *SolarEdge Monitoring* nog bij **Apparaten & diensten** (bijvoorbeeld omdat je de code handmatig hebt vervangen), dan biedt *Integratie toevoegen* ook **Bestaande installatie overzetten** aan. Daarbij blijven ook login en instellingen behouden.

### Inloggen en sessie
- De integratie logt in via AWS Cognito (SRP), net als de website. Je wachtwoord gaat niet over de lijn.
- Wachtwoord en tokens worden in de config entry bewaard. Het access token (1 uur) wordt automatisch vernieuwd met het refresh token (30 dagen). Daarna logt de integratie stil opnieuw in met je wachtwoord.
- Lukt dat niet (wachtwoord gewijzigd, of MFA vereist), dan toont Home Assistant de melding **"Opnieuw inloggen"**.

## Wat je krijgt

Devices: **site → omvormer(s) → optimizer(s)**, plus een **batterij** als je die hebt. Wat er precies verschijnt, hangt af van je installatie: alles wordt bij het opstarten uit de API ontdekt. De volledige mapping (bron per entity, device_class, eenheid, state_class, standaard aan/uit) staat in **[docs/entity-mapping.md](docs/entity-mapping.md)**.

| Device | Belangrijkste entities |
|---|---|
| Site | actueel vermogen, energie vandaag/maand/jaar/**totaal**, specifiek rendement, weer, alerts, vermogen beperkt; met meter ook verbruik, netafname/teruglevering, eigen verbruik, zelfvoorzienendheid |
| Omvormer | vermogen, energie vandaag, communicatie, en **alle telemetriemetrics** die SolarEdge voor jouw omvormertype aanbiedt (kernset aan, rest standaard uit) |
| Optimizer | energie vandaag, relatieve opbrengst, vermogen; spanning en stroom standaard uit; paneelgegevens als attributen |
| Batterij | laadniveau, vermogen (+ laden / − ontladen), status, geladen en ontladen energie vandaag |

### Energy-dashboard
- **Zonne-energie:** *Energie totaal* van de site, of per omvormer *Lifetime Positive AC Energy*.
- **Met meter:** de sensoren *Netafname vandaag* en *Teruglevering vandaag*.

### Statistieken importeren
De statistieken van een sensor beginnen pas op het moment dat je de integratie toevoegt. De historie ervoor haal je bij SolarEdge op en importeer je in de statistieken van de sensoren zelf, zodat grafieken en het Energy-dashboard doorlopen.

**Via de opties** (Instellingen → SolarEdge Monitoring CE → Configureren → *Statistieken importeren*):
1. Kies het device (site, omvormer of optimizer). Alleen devices met sensoren waarvan SolarEdge historie heeft staan in de lijst.
2. Kies de sensoren van dát device, het interval, de periode (van, en tot en met; leeg = vandaag) en wat er met bestaande statistieken gebeurt (overschrijven of alleen ontbrekende toevoegen).
3. De import draait; daarna zie je per sensor hoeveel rijen er geschreven zijn.

**Via de actie** `solaredge_monitoring_ce.import_statistics` (voor automatiseringen). Laat je `entity_id` weg, dan worden alle sensoren van het device met historie geïmporteerd:

```yaml
action: solaredge_monitoring_ce.import_statistics
data:
  device_id: <id van het device>
  entity_id:            # optioneel; sensoren van dit device
    - sensor.inverter_temperature
  start: "2026-08-01"   # optioneel; leeg bij max = eerste productiedag
  end: "2026-11-19"     # optioneel, tot en met; standaard vandaag
  interval: max         # max, five_minutes, hour (standaard) of day
  mode: missing         # overwrite (standaard) of missing: alleen ontbrekende rijen toevoegen
```

Welke sensoren historie hebben (bron: `generate-chart`, per 5 minuten):

| Device | Sensoren |
|---|---|
| Site | Energie totaal, Energie vandaag, Actueel vermogen, AC-vermogen (opgeteld over de omvormers) |
| Omvormer | Vermogen, Energie vandaag, en alle telemetriesensoren met een getal (spanning, stroom, temperatuur, lifetime-energie, …) |
| Optimizer | Vermogen, Paneelspanning, Uitgangsspanning, Stroom, Energie vandaag |

Batterij en meter hebben geen bron in deze API. Welke metrics er zijn, verschilt per installatie: de lijst komt bij het opstarten uit de API.

| Interval | Opgehaald | Wat er geschreven wordt |
|---|---|---|
| `max` (*Maximaal*) | eerst per 5 minuten, daarvóór per dag | zo veel en zo nauwkeurig mogelijk: uurrijen (en 5-minutenrijen binnen `keep_days`) zo ver terug als SolarEdge 5-minutendata levert, daarvóór één rij per dag tot de eerste productiedag. Laat je de begindatum leeg, dan begint hij bij de eerste productiedag. |
| `five_minutes` | per 5 minuten | 5-minutenstatistieken plus uurstatistieken. Home Assistant bewaart 5-minutenstatistieken maar zo lang als `keep_days` van de recorder (standaard 10 dagen); de uurrijen blijven. |
| `hour` | per 5 minuten | een uurstatistiek per uur |
| `day` | per dag | één rij per dag. Bij energie in het laatste uur van de dag (de stand aan het eind van de dag), bij momentwaarden in het eerste uur (alleen het daggemiddelde; minimum en maximum levert SolarEdge per dag niet). |

SolarEdge levert gegevens per 5 minuten of per uur alleen voor de **laatste 730 dagen** (omvormers), en optimizers alleen voor de **laatste 90 dagen**. Per request mag de periode beperkt zijn (31 dagen fijn, 32 dagen per dag voor momentwaarden, 14 dagen voor optimizers). De import houdt daar rekening mee, leert nieuwe grenzen uit de foutmeldingen en meldt in het resultaat wat er is overgeslagen. Alle gemeten limieten, foutmeldingen en de exporttool staan in **[docs/historie-limieten.md](docs/historie-limieten.md)**.

Hoe het werkt:
- **Momentwaarden** (vermogen, spanning, temperatuur): gemiddelde, minimum en maximum per periode. Eenheden worden omgerekend naar die van de sensor (bijv. °C → °F).
- **Tellers en energie per dag**: de dagproductie komt uit de delta-metric van SolarEdge (een dagwaarde van een teller is een daggemiddelde en dus onbruikbaar). Op dagen waar al uurstatistieken zijn, of waar de reeks aansluit op bestaande statistieken, wordt per 5 minuten opgehaald, zodat die uren kloppen.
- **Tellers en energie**: de som sluit aan op de statistiek vóór de periode. Bestaande statistieken binnen de periode worden met dezelfde reeks herschreven en alles erna schuift mee, zodat er geen sprong ontstaat. *Energie vandaag* begint elke dag weer op 0; de som loopt door.
- Dezelfde import nog een keer doen verandert niets. Je kunt later ook een andere periode of een fijner interval importeren.
- **Alleen ontbrekende** (`mode: missing`): bestaande statistieken blijven precies zoals ze zijn; alleen uren (en 5-minuten) zonder statistiek worden toegevoegd. De som van een nieuwe rij sluit aan op de dichtstbijzijnde bestaande rij ervóór (vóór de eerste bestaande rij: erna), en er schuift niets mee. Handig om een gat te vullen, bijvoorbeeld toen Home Assistant uit stond. Bij momentwaarden krijgt een dag met al uurstatistieken geen extra daggemiddelde.
- Energie eindigt uiterlijk bij de laatste uurstatistiek: vanaf daar telt de recorder zelf verder. Heeft een sensor nog geen statistieken (net toegevoegd), dan loopt de import tot nu en zet de recorder de som daarna voort.

### Opties
**Instellingen → SolarEdge Monitoring CE → Configureren:**
- pollintervallen per soort data (live 60 s, energie 5 min, telemetrie en panelen 15 min, weer en alerts 30 min)
- updatevenster voor productiedata (live, energie, telemetrie, panelen): altijd (standaard), alleen tussen twee tijden, of alleen tussen zonsopgang en zonsondergang op basis van twee timestamp-sensoren naar keuze (bijv. de eigen Zonsopkomst/Zonsondergang of `sensor.sun_next_rising`/`sensor.sun_next_setting`). Buiten het venster houden de sensoren hun laatste waarde; weer, alerts en communicatie worden altijd bijgewerkt. Opent het venster, dan wordt binnen een minuut opgehaald.
- devices per optimizer aan/uit
- welke omvormermetrics opgehaald worden (de lijst wordt automatisch gevuld vanuit de API)
- aantal dagen (actie zonder begindatum) en standaardinterval voor het importeren van historie (standaard 14 dagen, 1 uur)

## Ontwikkeling

```
custom_components/solaredge_monitoring_ce/
  api/            Python-client (port van de .NET-client): srp, auth, transport, models, client
  discovery.py    bouwt het SiteModel (apparaten + metrics) uit de API
  metrics.py      metric-metadata → device_class / eenheid / state_class
  coordinator.py  6 coordinators met eigen intervallen
  update_window.py  updatevenster (tijden of zon) voor de coordinators met productiedata
  sensor.py  binary_sensor.py  weather.py  config_flow.py  diagnostics.py
  statistics_import.py  historie importeren in de recorderstatistieken; services.py registreert de actie
tests/api          API-client (draait ook op Windows)
tests/integration  HA-integratietests (pytest-homeassistant-custom-component)
tests/live         opt-in contracttests tegen de echte API
```

Home Assistant draait niet op Windows. Draai de tests op Windows daarom in Docker:

```powershell
docker build -t solaredge-ha-tests -f tests/Dockerfile tests
```
```powershell
docker run --rm -v "${PWD}:/work" solaredge-ha-tests
```

Alleen de API-tests, direct op Windows:

```powershell
.venv\Scripts\python -m pytest tests/api -p no:homeassistant
```

Live contracttests (echte requests, alleen lezen, account zonder MFA):

```powershell
$env:SOLAREDGE_LIVE_TESTS='1'; $env:SOLAREDGE_USERNAME='jij@example.com'; $env:SOLAREDGE_PASSWORD='…'; .venv\Scripts\python -m pytest tests/live -p no:homeassistant -s
```

### Logo
Het logo en icoon staan in `custom_components/solaredge_monitoring_ce/brand/`: `icon.png` (256×256), `icon@2x.png` (512×512) en `logo.png` (256 px hoog). Home Assistant 2026.10+ toont die zelf voor custom integrations, dus indienen bij home-assistant/brands is niet nodig. Ontbrekende varianten (`logo@2x.png`, `dark_*.png`) vult HA aan met de bestaande bestanden.

## Licentie

MIT, zie [LICENSE](LICENSE).
