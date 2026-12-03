"""Constanten van de SolarEdge Monitoring CE-integratie."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "solaredge_monitoring_ce"
MANUFACTURER: Final = "SolarEdge"

CONF_SITE_ID: Final = "site_id"
CONF_SITE_NAME: Final = "site_name"
CONF_TOKENS: Final = "tokens"

# Overzetten van de oude integratie (zelfde code onder het domein van vóór de hernoeming)
OLD_DOMAIN: Final = "solaredge_monitoring"
CONF_MIGRATE_FROM: Final = "migrate_from"  # entry_id van de oude installatie, tot het overzetten klaar is

# Opties
CONF_LIVE_INTERVAL: Final = "live_interval"  # seconden
CONF_ENERGY_INTERVAL: Final = "energy_interval"  # minuten
CONF_TELEMETRY_INTERVAL: Final = "telemetry_interval"  # minuten
CONF_PANELS_INTERVAL: Final = "panels_interval"  # minuten
CONF_INFO_INTERVAL: Final = "info_interval"  # minuten
CONF_INCLUDE_OPTIMIZERS: Final = "include_optimizers"
CONF_TELEMETRY_METRICS: Final = "telemetry_metrics"  # lijst "categorie.uri"; leeg = alle ontdekte
CONF_HISTORY_DAYS: Final = "history_days"  # actie zonder begindatum: aantal dagen tot en met vandaag
CONF_HISTORY_INTERVAL: Final = "history_interval"  # standaardinterval bij importeren via de opties

# Updatevenster: productiedata (live, energy, telemetry, panels) alleen binnen dit venster ophalen
CONF_UPDATE_WINDOW: Final = "update_window"
CONF_WINDOW_START: Final = "window_start"  # "HH:MM:SS"
CONF_WINDOW_END: Final = "window_end"  # "HH:MM:SS"
CONF_SUNRISE_ENTITY: Final = "sunrise_entity"  # sensor met device_class timestamp
CONF_SUNSET_ENTITY: Final = "sunset_entity"  # sensor met device_class timestamp
UPDATE_WINDOW_ALWAYS: Final = "always"
UPDATE_WINDOW_TIME: Final = "time"
UPDATE_WINDOW_SUN: Final = "sun"
UPDATE_WINDOWS: Final = (UPDATE_WINDOW_ALWAYS, UPDATE_WINDOW_TIME, UPDATE_WINDOW_SUN)
WINDOW_KEYS: Final = (CONF_WINDOW_START, CONF_WINDOW_END, CONF_SUNRISE_ENTITY, CONF_SUNSET_ENTITY)
DEFAULT_WINDOW_START: Final = "06:00:00"
DEFAULT_WINDOW_END: Final = "22:00:00"

HISTORY_INTERVAL_FIVE_MINUTES: Final = "five_minutes"
HISTORY_INTERVAL_HOUR: Final = "hour"
HISTORY_INTERVAL_DAY: Final = "day"
HISTORY_INTERVAL_MAX: Final = "max"  # zo veel en zo nauwkeurig mogelijk: eerst 5 minuten, daarna per dag
HISTORY_INTERVALS: Final = (
    HISTORY_INTERVAL_MAX,
    HISTORY_INTERVAL_FIVE_MINUTES,
    HISTORY_INTERVAL_HOUR,
    HISTORY_INTERVAL_DAY,
)
HISTORY_MODE_OVERWRITE: Final = "overwrite"  # bestaande statistieken in de periode herschrijven, latere sommen verschuiven
HISTORY_MODE_MISSING: Final = "missing"  # alleen ontbrekende rijen toevoegen; bestaande blijven zoals ze zijn
HISTORY_MODES: Final = (HISTORY_MODE_OVERWRITE, HISTORY_MODE_MISSING)
DEFAULT_HISTORY_DAYS: Final = 14
MAX_HISTORY_DAYS: Final = 3650

DEFAULT_LIVE_INTERVAL: Final = 60
DEFAULT_ENERGY_INTERVAL: Final = 5
DEFAULT_TELEMETRY_INTERVAL: Final = 15
DEFAULT_PANELS_INTERVAL: Final = 15
DEFAULT_INFO_INTERVAL: Final = 30
STATIC_INTERVAL: Final = timedelta(hours=24)

# Tijdvenster voor telemetrie: laatste niet-null punt uit de afgelopen periode
TELEMETRY_WINDOW: Final = timedelta(hours=2)

# Omvormermetrics die standaard ingeschakeld zijn; alle andere ontdekte metrics zijn standaard uitgeschakeld
CORE_METRICS: Final = frozenset(
    {
        "measurements.active_power",
        "measurements.ac_voltage",
        "measurements.ac_current",
        "measurements.ac_frequency",
        "measurements.dc_voltage",
        "measurements.temperature",
        "measurements.power_factor",
        "measurements.lifetime_positive_ac_energy",
        "pv_measurements.power",
    }
)

# Meer optimizers per request zou de URL/body onnodig groot maken
OPTIMIZER_BATCH_SIZE: Final = 50
