"""Config flow: inloggen (met MFA), site kiezen, opnieuw inloggen (reauth) en opties."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import date, time
import logging
from typing import Any

import aiohttp
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    SOURCE_IGNORE,
    ConfigEntry,
    ConfigEntryDisabler,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    DateSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
    TimeSelector,
)
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .api import (
    AuthenticationError,
    AuthTokens,
    CognitoAuthenticator,
    InvalidCredentialsError,
    MfaRequiredError,
    SolarEdgeError,
    SolarEdgeMonitoringClient,
)
from .const import (
    CONF_ENERGY_INTERVAL,
    CONF_HISTORY_DAYS,
    CONF_HISTORY_INTERVAL,
    CONF_INCLUDE_OPTIMIZERS,
    CONF_INFO_INTERVAL,
    CONF_LIVE_INTERVAL,
    CONF_MIGRATE_FROM,
    CONF_PANELS_INTERVAL,
    CONF_SITE_ID,
    CONF_SITE_NAME,
    CONF_SUNRISE_ENTITY,
    CONF_SUNSET_ENTITY,
    CONF_TELEMETRY_INTERVAL,
    CONF_TELEMETRY_METRICS,
    CONF_TOKENS,
    CONF_UPDATE_WINDOW,
    CONF_WINDOW_END,
    CONF_WINDOW_START,
    DEFAULT_ENERGY_INTERVAL,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_INFO_INTERVAL,
    DEFAULT_LIVE_INTERVAL,
    DEFAULT_PANELS_INTERVAL,
    DEFAULT_TELEMETRY_INTERVAL,
    DEFAULT_WINDOW_END,
    DEFAULT_WINDOW_START,
    DOMAIN,
    HISTORY_INTERVAL_HOUR,
    HISTORY_INTERVAL_MAX,
    HISTORY_INTERVALS,
    HISTORY_MODE_OVERWRITE,
    HISTORY_MODES,
    MAX_HISTORY_DAYS,
    OLD_DOMAIN,
    UPDATE_WINDOW_ALWAYS,
    UPDATE_WINDOW_SUN,
    UPDATE_WINDOW_TIME,
    UPDATE_WINDOWS,
    WINDOW_KEYS,
)
from .services import async_run_import, summary
from .statistics_import import ImportResult, importable_metrics

_LOGGER = logging.getLogger(__name__)

CONF_DEVICE = "device"
CONF_METRICS = "metrics"
CONF_INTERVAL = "interval"
CONF_START = "start"
CONF_END = "end"
CONF_MODE = "mode"

CONF_MFA_CODE = "mfa_code"
CONF_OLD_ENTRY = "old_entry"

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
        ),
    }
)
MFA_SCHEMA = vol.Schema({vol.Required(CONF_MFA_CODE): str})


class SolarEdgeMonitoringConfigFlow(ConfigFlow, domain=DOMAIN):
    """Inloggen bij monitoring.solaredge.com en een site kiezen."""

    VERSION = 1

    def __init__(self) -> None:
        """Lege flow."""
        self._username = ""
        self._password = ""
        self._mfa: MfaRequiredError | None = None
        self._tokens: AuthTokens | None = None
        self._sites: dict[str, tuple[str, str | None]] = {}
        self._old: ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SolarEdgeOptionsFlow:
        """Opties: intervallen, optimizers en telemetriemetrics."""
        return SolarEdgeOptionsFlow()

    def _authenticator(self) -> CognitoAuthenticator:
        return CognitoAuthenticator(async_get_clientsession(self.hass))

    async def _login(self, errors: dict[str, str]) -> bool:
        """Log in met de opgegeven gegevens; ``True`` als er tokens zijn."""
        try:
            self._tokens = await self._authenticator().async_login(self._username, self._password)
            return True
        except MfaRequiredError as err:
            self._mfa = err
        except InvalidCredentialsError:
            errors["base"] = "invalid_auth"
        except (AuthenticationError, aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.warning("Inloggen bij SolarEdge mislukt: %s", err)
            errors["base"] = "cannot_connect"
        return False

    # --- Begin: overzetten of nieuw ------------------------------------------------------------

    def _old_entries(self) -> list[ConfigEntry]:
        """Installaties van de oude integratie die overgezet kunnen worden."""
        return [e for e in self.hass.config_entries.async_entries(OLD_DOMAIN) if e.source != SOURCE_IGNORE]

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Is de oude integratie aanwezig, dan eerst de keuze tussen overzetten en een nieuwe installatie."""
        if self._old_entries():
            return self.async_show_menu(step_id="user", menu_options=["migrate", "login"])
        return await self.async_step_login()

    # --- Overzetten van de oude integratie -------------------------------------------------------

    async def async_step_migrate(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Kies de oude installatie (automatisch als er maar één is)."""
        old_entries = {e.entry_id: e for e in self._old_entries()}
        if user_input is None and len(old_entries) == 1:
            user_input = {CONF_OLD_ENTRY: next(iter(old_entries))}
        if user_input is not None and (old := old_entries.get(user_input[CONF_OLD_ENTRY])) is not None:
            self._old = old
            await self.async_set_unique_id(old.unique_id or str(old.data[CONF_SITE_ID]))
            if existing := self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, self.unique_id):
                if existing.data.get(CONF_MIGRATE_FROM) == old.entry_id:
                    # Al eerder bevestigd maar nog niet afgerond: opnieuw proberen in plaats van weggooien
                    self.hass.config_entries.async_schedule_reload(existing.entry_id)
                    return self.async_abort(reason="migration_pending", description_placeholders={"site": old.title})
                return await self.async_step_migrate_replace()
            return await self.async_step_migrate_confirm()

        options = [
            SelectOptionDict(value=e.entry_id, label=f"{e.title} ({e.data.get(CONF_SITE_ID, e.unique_id)})")
            for e in old_entries.values()
        ]
        return self.async_show_form(
            step_id="migrate",
            data_schema=vol.Schema({vol.Required(CONF_OLD_ENTRY): SelectSelector(SelectSelectorConfig(options=options))}),
        )

    async def async_step_migrate_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Bevestig het overzetten."""
        if user_input is not None:
            return await self._start_migration()
        return self._migrate_form("migrate_confirm")

    async def async_step_migrate_replace(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Bevestig het overzetten; de nieuwe installatie die er al is, wordt eerst verwijderd."""
        if user_input is not None:
            if existing := self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, self.unique_id):
                await self.hass.config_entries.async_remove(existing.entry_id)
            return await self._start_migration()
        return self._migrate_form("migrate_replace")

    def _migrate_form(self, step_id: str) -> ConfigFlowResult:
        assert self._old is not None
        return self.async_show_form(
            step_id=step_id, data_schema=vol.Schema({}), description_placeholders={"site": self._old.title}
        )

    async def _start_migration(self) -> ConfigFlowResult:
        """Schakel de oude installatie uit en maak de nieuwe aan; het overzetten zelf gebeurt bij de eerste start."""
        old = self._old
        assert old is not None
        # Uitschakelen stopt de oude installatie en houdt haar ook na een herstart uit, zodat haar entities vrij zijn
        await self.hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)
        return self.async_create_entry(
            title=old.title, data={**old.data, CONF_MIGRATE_FROM: old.entry_id}, options=dict(old.options)
        )

    # --- Nieuwe installatie ----------------------------------------------------------------------

    async def async_step_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """E-mailadres en wachtwoord."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._username = user_input[CONF_USERNAME].strip()
            self._password = user_input[CONF_PASSWORD]
            if await self._login(errors):
                return await self.async_step_site()
            if self._mfa:
                return await self.async_step_mfa()
        return self.async_show_form(
            step_id="login", data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input), errors=errors
        )

    async def async_step_mfa(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """MFA-code (sms of authenticator-app)."""
        errors: dict[str, str] = {}
        assert self._mfa is not None
        if user_input is not None:
            try:
                self._tokens = await self._authenticator().async_respond_to_mfa(
                    self._mfa, user_input[CONF_MFA_CODE], self._username
                )
            except InvalidCredentialsError:
                errors["base"] = "invalid_mfa"
            except (AuthenticationError, aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                self._mfa = None
                if self.source == "reauth":
                    return self._finish_reauth()
                return await self.async_step_site()
        return self.async_show_form(
            step_id="mfa",
            data_schema=MFA_SCHEMA,
            errors=errors,
            description_placeholders={"mfa_type": "sms" if self._mfa.mfa_type == "SMS_MFA" else "authenticator-app"},
        )

    async def async_step_site(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Kies de site (automatisch als er maar één is)."""
        errors: dict[str, str] = {}
        if not self._sites:
            assert self._tokens is not None
            client = SolarEdgeMonitoringClient(async_get_clientsession(self.hass), bearer_token=self._tokens.access_token)
            try:
                result = await client.site_list.search_sites()
            except SolarEdgeError as err:
                _LOGGER.warning("Sites ophalen mislukt: %s", err)
                return self.async_abort(reason="cannot_connect")
            self._sites = {str(s.solar_field_id): (s.name or str(s.solar_field_id), s.time_zone) for s in result.page}
            if not self._sites:
                return self.async_abort(reason="no_sites")

        if user_input is None and len(self._sites) == 1:
            user_input = {CONF_SITE_ID: next(iter(self._sites))}

        if user_input is not None:
            site_id = user_input[CONF_SITE_ID]
            await self.async_set_unique_id(site_id)
            self._abort_if_unique_id_configured()
            name = self._sites[site_id][0]
            assert self._tokens is not None
            return self.async_create_entry(
                title=name,
                data={
                    CONF_USERNAME: self._username,
                    CONF_PASSWORD: self._password,
                    CONF_SITE_ID: int(site_id),
                    CONF_SITE_NAME: name,
                    CONF_TOKENS: self._tokens.as_dict(),
                },
            )

        options = [SelectOptionDict(value=sid, label=f"{name} ({sid})") for sid, (name, _) in self._sites.items()]
        return self.async_show_form(
            step_id="site",
            data_schema=vol.Schema({vol.Required(CONF_SITE_ID): SelectSelector(SelectSelectorConfig(options=options))}),
            errors=errors,
        )

    # --- Opnieuw inloggen ------------------------------------------------------------------------

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start opnieuw inloggen (wachtwoord gewijzigd, refresh verlopen of MFA nodig)."""
        self._username = entry_data[CONF_USERNAME]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Wachtwoord opnieuw invoeren."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._password = user_input[CONF_PASSWORD]
            if await self._login(errors):
                return self._finish_reauth()
            if self._mfa:
                return await self.async_step_mfa()
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}
            ),
            errors=errors,
            description_placeholders={"username": self._username},
        )

    def _finish_reauth(self) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        assert self._tokens is not None
        return self.async_update_reload_and_abort(
            entry, data_updates={CONF_PASSWORD: self._password, CONF_TOKENS: self._tokens.as_dict()}
        )


class SolarEdgeOptionsFlow(OptionsFlowWithReload):
    """Instellingen (pollintervallen, optimizer-devices, telemetriemetrics, historie) en statistieken importeren."""

    _device_id: str
    _task: asyncio.Task[ImportResult]
    _settings: dict[str, Any]

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Menu: instellingen of statistieken importeren (alleen als de integratie geladen is)."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return await self.async_step_settings()
        return self.async_show_menu(step_id="init", menu_options=["settings", "import_device"])

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Eén formulier met alle instellingen; bij een updatevenster volgt een stap voor de tijden of sensoren."""
        options = self.config_entry.options
        if user_input is not None:
            # Venstergegevens van een eerdere keuze bewaren, zodat ze bij terugschakelen weer klaarstaan
            self._settings = {**{k: options[k] for k in WINDOW_KEYS if k in options}, **user_input}
            mode = user_input.get(CONF_UPDATE_WINDOW, UPDATE_WINDOW_ALWAYS)
            if mode == UPDATE_WINDOW_TIME:
                return await self.async_step_window_time()
            if mode == UPDATE_WINDOW_SUN:
                return await self.async_step_window_sun()
            return self.async_create_entry(data=self._settings)

        metric_options: list[SelectOptionDict] = []
        runtime = getattr(self.config_entry, "runtime_data", None)
        if runtime is not None:
            seen: set[str] = set()
            for specs in runtime.model.metrics.values():
                for spec in specs:
                    if spec.key not in seen:
                        seen.add(spec.key)
                        unit = f" ({spec.unit})" if spec.unit else ""
                        metric_options.append(SelectOptionDict(value=spec.key, label=f"{spec.name}{unit} – {spec.category}"))

        def minutes(default: int, maximum: int) -> NumberSelector:
            return NumberSelector(
                NumberSelectorConfig(min=1, max=maximum, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="min")
            )

        schema: dict[Any, Any] = {
            vol.Required(CONF_LIVE_INTERVAL, default=options.get(CONF_LIVE_INTERVAL, DEFAULT_LIVE_INTERVAL)): NumberSelector(
                NumberSelectorConfig(min=15, max=3600, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="s")
            ),
            vol.Required(CONF_ENERGY_INTERVAL, default=options.get(CONF_ENERGY_INTERVAL, DEFAULT_ENERGY_INTERVAL)): minutes(
                DEFAULT_ENERGY_INTERVAL, 120
            ),
            vol.Required(
                CONF_TELEMETRY_INTERVAL, default=options.get(CONF_TELEMETRY_INTERVAL, DEFAULT_TELEMETRY_INTERVAL)
            ): minutes(DEFAULT_TELEMETRY_INTERVAL, 240),
            vol.Required(CONF_PANELS_INTERVAL, default=options.get(CONF_PANELS_INTERVAL, DEFAULT_PANELS_INTERVAL)): minutes(
                DEFAULT_PANELS_INTERVAL, 240
            ),
            vol.Required(CONF_INFO_INTERVAL, default=options.get(CONF_INFO_INTERVAL, DEFAULT_INFO_INTERVAL)): minutes(
                DEFAULT_INFO_INTERVAL, 1440
            ),
            vol.Required(CONF_UPDATE_WINDOW, default=options.get(CONF_UPDATE_WINDOW, UPDATE_WINDOW_ALWAYS)): SelectSelector(
                SelectSelectorConfig(
                    options=list(UPDATE_WINDOWS), translation_key=CONF_UPDATE_WINDOW, mode=SelectSelectorMode.LIST
                )
            ),
            vol.Required(CONF_INCLUDE_OPTIMIZERS, default=options.get(CONF_INCLUDE_OPTIMIZERS, True)): bool,
            vol.Required(CONF_HISTORY_DAYS, default=options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS)): NumberSelector(
                NumberSelectorConfig(min=1, max=MAX_HISTORY_DAYS, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="d")
            ),
            vol.Required(
                CONF_HISTORY_INTERVAL, default=options.get(CONF_HISTORY_INTERVAL, HISTORY_INTERVAL_HOUR)
            ): SelectSelector(
                SelectSelectorConfig(
                    options=list(HISTORY_INTERVALS), translation_key=CONF_HISTORY_INTERVAL, mode=SelectSelectorMode.LIST
                )
            ),
        }
        if metric_options:
            schema[vol.Optional(CONF_TELEMETRY_METRICS, default=options.get(CONF_TELEMETRY_METRICS, []))] = SelectSelector(
                SelectSelectorConfig(options=metric_options, multiple=True)
            )
        return self.async_show_form(step_id="settings", data_schema=vol.Schema(schema))

    async def async_step_window_time(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Updatevenster tussen twee vaste tijden."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if time.fromisoformat(user_input[CONF_WINDOW_START]) == time.fromisoformat(user_input[CONF_WINDOW_END]):
                errors["base"] = "same_time"
            else:
                return self.async_create_entry(data={**self._settings, **user_input})
        schema = vol.Schema(
            {
                vol.Required(CONF_WINDOW_START): TimeSelector(),
                vol.Required(CONF_WINDOW_END): TimeSelector(),
            }
        )
        suggested = {
            CONF_WINDOW_START: self._settings.get(CONF_WINDOW_START, DEFAULT_WINDOW_START),
            CONF_WINDOW_END: self._settings.get(CONF_WINDOW_END, DEFAULT_WINDOW_END),
        }
        return self.async_show_form(
            step_id="window_time",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or suggested),
            errors=errors,
        )

    async def async_step_window_sun(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Updatevenster tussen zonsopgang en zonsondergang, uit twee timestamp-sensoren."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_SUNRISE_ENTITY] == user_input[CONF_SUNSET_ENTITY]:
                errors["base"] = "same_entity"
            else:
                return self.async_create_entry(data={**self._settings, **user_input})
        timestamp = EntitySelector(EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.TIMESTAMP))
        schema = vol.Schema({vol.Required(CONF_SUNRISE_ENTITY): timestamp, vol.Required(CONF_SUNSET_ENTITY): timestamp})
        # Standaard de eigen zonsopgang/-ondergangsensoren van de site
        registry = er.async_get(self.hass)
        site_id = self.config_entry.data[CONF_SITE_ID]
        suggested: dict[str, Any] = {}
        for key, sensor_key in ((CONF_SUNRISE_ENTITY, "sunrise"), (CONF_SUNSET_ENTITY, "sunset")):
            value = self._settings.get(key) or registry.async_get_entity_id("sensor", DOMAIN, f"{site_id}_site_{sensor_key}")
            if value:
                suggested[key] = value
        return self.async_show_form(
            step_id="window_sun",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or suggested),
            errors=errors,
        )

    async def async_step_import_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Kies het device; alleen devices met minstens één sensor met historie."""
        model = self.config_entry.runtime_data.model
        devices = [
            d
            for d in dr.async_entries_for_config_entry(dr.async_get(self.hass), self.config_entry.entry_id)
            if importable_metrics(self.hass, model, d.id)
        ]
        if not devices:
            return self.async_abort(reason="no_importable_devices")
        if user_input is not None:
            self._device_id = user_input[CONF_DEVICE]
            return await self.async_step_import_metrics()
        options = [SelectOptionDict(value=d.id, label=d.name_by_user or d.name or d.id) for d in devices]
        schema = vol.Schema(
            {vol.Required(CONF_DEVICE): SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN))}
        )
        return self.async_show_form(step_id="import_device", data_schema=schema)

    async def async_step_import_metrics(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Kies de sensoren van dit device, het interval en de periode."""
        metrics = importable_metrics(self.hass, self.config_entry.runtime_data.model, self._device_id)
        errors: dict[str, str] = {}
        today = dt_util.now().date()
        if user_input is not None:
            start: date | None = cv.date(user_input[CONF_START]) if user_input.get(CONF_START) else None
            end: date = cv.date(user_input[CONF_END]) if user_input.get(CONF_END) else today
            chosen = [m for m in metrics if m.entity_id in user_input[CONF_METRICS]]
            if start is not None and start > end:
                errors[CONF_END] = "invalid_period"
            elif not chosen:
                errors[CONF_METRICS] = "no_metrics"
            else:
                self._task = self.hass.async_create_task(
                    async_run_import(
                        self.hass,
                        self.config_entry,
                        chosen,
                        start,
                        end,
                        user_input[CONF_INTERVAL],
                        user_input.get(CONF_MODE, HISTORY_MODE_OVERWRITE),
                    )
                )
                return await self.async_step_import_progress()

        options = self.config_entry.options
        metric_options = [SelectOptionDict(value=m.entity_id, label=_metric_label(self.hass, m)) for m in metrics]
        schema = vol.Schema(
            {
                vol.Required(CONF_METRICS): SelectSelector(SelectSelectorConfig(options=metric_options, multiple=True)),
                vol.Required(CONF_INTERVAL, default=options.get(CONF_HISTORY_INTERVAL, HISTORY_INTERVAL_MAX)): SelectSelector(
                    SelectSelectorConfig(
                        options=list(HISTORY_INTERVALS), translation_key=CONF_HISTORY_INTERVAL, mode=SelectSelectorMode.LIST
                    )
                ),
                vol.Optional(CONF_START): DateSelector(),
                vol.Optional(CONF_END): DateSelector(),
                vol.Required(CONF_MODE, default=HISTORY_MODE_OVERWRITE): SelectSelector(
                    SelectSelectorConfig(options=list(HISTORY_MODES), translation_key=CONF_MODE, mode=SelectSelectorMode.LIST)
                ),
            }
        )
        device = dr.async_get(self.hass).async_get(self._device_id)
        return self.async_show_form(
            step_id="import_metrics",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
            description_placeholders={"device": (device.name_by_user or device.name or "") if device else ""},
        )

    async def async_step_import_progress(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Wacht op de import."""
        if not self._task.done():
            return self.async_show_progress(step_id="import_progress", progress_action="importing", progress_task=self._task)
        return self.async_show_progress_done(next_step_id="import_finished")

    async def async_step_import_finished(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Toon het resultaat (of de fout)."""
        try:
            result = self._task.result()
        except HomeAssistantError as err:
            return self.async_abort(reason="import_failed", description_placeholders={"error": str(err)})
        except Exception as err:
            _LOGGER.exception("Statistieken importeren mislukt")
            return self.async_abort(reason="import_failed", description_placeholders={"error": str(err) or type(err).__name__})
        return self.async_abort(reason="import_finished", description_placeholders={"summary": summary(self.hass, result)})


def _metric_label(hass: Any, metric: Any) -> str:
    """Naam van de sensor met de eenheid erachter."""
    state = hass.states.get(metric.entity_id)
    unit = state.attributes.get("unit_of_measurement") if state else None
    return f"{metric.name} ({unit})" if unit else metric.name
