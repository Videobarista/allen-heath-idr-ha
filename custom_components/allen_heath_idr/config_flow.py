"""Config flow for the Allen & Heath iDR integration."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import network
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.selector import (
    BooleanSelector,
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
)
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .client import (
    GENERIC_MODEL,
    IdrAuthError,
    IdrClient,
    IdrConnectionError,
    IdrError,
    IdrIdentity,
    is_valid_password,
)
from .const import (
    CONF_CROSSPOINTS,
    CONF_GROUPS,
    CONF_INPUTS,
    CONF_OUTPUTS,
    CONF_SCAN_INTERVAL,
    DEFAULT_INPUTS,
    DEFAULT_OUTPUTS,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_CHANNELS,
    MAX_SCAN_INTERVAL,
    MIN_CHANNELS,
    MIN_SCAN_INTERVAL,
)
from .search import async_find_allen_heath_devices

_LOGGER = logging.getLogger(__name__)

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): cv.port,
        vol.Optional(CONF_PASSWORD): PASSWORD_SELECTOR,
    }
)

REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR})

#: Longest valid DNS name; nothing longer can be a real host.
MAX_HOST_LENGTH = 253

#: What the prompt of a real iDR says. A discovered device is only offered when it
#: identifies itself as one of these: Allen & Heath's other products can have a MAC
#: address in the same range.
IDR_MODELS = frozenset({"iDR4", "iDR8"})

#: Seconds to wait between attempts to talk to a discovered device. The iDR asks for
#: its IP address while it's still starting up, which takes 10 to 35 seconds.
#: Module-level so tests can shrink them.
DISCOVERY_RETRY_DELAYS: tuple[float, ...] = (5, 10, 20)


def _check_host(host: str) -> bool:
    """Return whether a host looks like a usable IP address or hostname."""
    return (
        0 < len(host) <= MAX_HOST_LENGTH
        and host.isprintable()
        and not any(char.isspace() for char in host)
    )


def _parse_connection_input(
    user_input: dict[str, Any],
) -> tuple[str, int, str | None, dict[str, str]]:
    """Clean up and check host/port/password, returning them plus any form errors."""
    errors: dict[str, str] = {}
    host = str(user_input[CONF_HOST]).strip()
    if not _check_host(host):
        errors[CONF_HOST] = "invalid_host"
    port = int(user_input.get(CONF_PORT, DEFAULT_PORT))
    password = user_input.get(CONF_PASSWORD) or None
    if password is not None and not is_valid_password(password):
        errors[CONF_PASSWORD] = "invalid_password_chars"
    return host, port, password, errors


async def _async_validate(host: str, port: int, password: str | None) -> IdrIdentity:
    """Connect to an iDR and return its identity, letting IdrError propagate."""
    client = IdrClient(host, port, password)
    try:
        return await client.async_get_identity()
    finally:
        await client.async_close()


async def _async_probe(host: str) -> IdrIdentity | None:
    """Identify a discovered device, giving one that is still starting up some time.

    Returns None if it asks for a password, so its identity isn't known yet.
    """
    for delay in DISCOVERY_RETRY_DELAYS:
        try:
            return await _async_validate(host, DEFAULT_PORT, None)
        except IdrAuthError:
            return None
        except IdrConnectionError as err:
            _LOGGER.debug("Discovered device doesn't answer yet: %s", err)
            await asyncio.sleep(delay)
    try:
        return await _async_validate(host, DEFAULT_PORT, None)
    except IdrAuthError:
        return None


def _is_ip_address(host: str) -> bool:
    """Return whether a configured host is an IP address rather than a host name."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _error_key(err: IdrError) -> str:
    """Map a client error to a config flow error/abort key."""
    if isinstance(err, IdrAuthError):
        return "invalid_auth"
    if isinstance(err, IdrConnectionError):
        return "cannot_connect"
    return "invalid_response"


class IdrConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for the Allen & Heath iDR integration."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        #: The iDRs that the search found: name and MAC address per IP address.
        self._found: dict[str, tuple[str, str]] = {}
        # Set for a discovered device only:
        self._discovered_host = ""
        self._discovered_model = GENERIC_MODEL
        self._needs_password = False

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user pick an iDR found on the network, or enter its address."""
        errors: dict[str, str] = {}
        if user_input is None:
            self._found = await self._async_search()
        else:
            host, port, password, errors = _parse_connection_input(user_input)
            if not errors:
                self._async_abort_entries_match({CONF_HOST: host, CONF_PORT: port})
                try:
                    identity = await _async_validate(host, port, password)
                except IdrError as err:
                    errors["base"] = _error_key(err)
            if not errors:
                if host in self._found:
                    # Lets Home Assistant recognise it from now on, see async_step_dhcp.
                    await self.async_set_unique_id(self._found[host][1], raise_on_progress=False)
                    self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=identity.unit_name or host,
                    data={CONF_HOST: host, CONF_PORT: port, CONF_PASSWORD: password},
                )

        schema = USER_SCHEMA
        # What was typed before an error, except the password: that isn't sent back.
        suggested = {k: v for k, v in (user_input or {}).items() if k != CONF_PASSWORD}
        if self._found:
            options = [
                SelectOptionDict(value=host, label=f"{name} - {host}")
                for host, (name, _) in self._found.items()
            ]
            schema = USER_SCHEMA.extend(
                {
                    vol.Required(CONF_HOST): SelectSelector(
                        SelectSelectorConfig(
                            options=options, custom_value=True, mode=SelectSelectorMode.DROPDOWN
                        )
                    )
                }
            )
            suggested = {CONF_HOST: options[0]["value"], **suggested}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders={"found": str(len(self._found))},
        )

    async def _async_search(self) -> dict[str, tuple[str, str]]:
        """Return the iDRs on Home Assistant's own network that aren't configured yet."""
        interfaces = [
            f"{address['address']}/{address['network_prefix']}"
            for adapter in await network.async_get_adapters(self.hass)
            if adapter["enabled"]
            for address in adapter["ipv4"]
        ]
        candidates = {
            host: mac
            for host, mac in (await async_find_allen_heath_devices(interfaces)).items()
            if self._async_entry_for_mac(mac) is None and not self._async_is_address_in_use(host)
        }

        async def _async_name(host: str) -> str | None:
            """Return what to call the device in the list, or None if it's not an iDR."""
            try:
                identity = await _async_validate(host, DEFAULT_PORT, None)
            except IdrAuthError:
                return "iDR"
            except IdrError as err:
                _LOGGER.debug("Allen & Heath device found that isn't an iDR: %s", err)
                return None
            if identity.model not in IDR_MODELS:
                return None
            return f"{identity.unit_name or 'iDR'} ({identity.model})"

        names = await asyncio.gather(*(_async_name(host) for host in candidates))
        return {
            host: (name, mac)
            for (host, mac), name in zip(candidates.items(), names, strict=True)
            if name is not None
        }

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """Handle an Allen & Heath device that Home Assistant saw on the network."""
        host = discovery_info.ip
        mac = dr.format_mac(discovery_info.macaddress)
        if (entry := self._async_entry_for_mac(mac)) is not None:
            self._async_update_known_entry(entry, mac, host)
            # Home Assistant records the discovery on the entry with this unique ID, so
            # it can offer the iDR again if the user ever removes that entry.
            await self.async_set_unique_id(mac, raise_on_progress=False)
            return self.async_abort(reason="already_configured")
        self._async_abort_if_address_in_use(host)
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()  # the user chose to ignore this one

        try:
            identity = await _async_probe(host)
        except IdrConnectionError:
            return self.async_abort(reason="cannot_connect")
        except IdrError:
            return self.async_abort(reason="not_an_idr")
        if identity is not None and identity.model not in IDR_MODELS:
            return self.async_abort(reason="not_an_idr")

        self._discovered_host = host
        if identity is None:
            self._needs_password = True
            self.context["title_placeholders"] = {"name": f"iDR ({host})"}
        else:
            self._discovered_model = identity.model
            self.context["title_placeholders"] = {
                "name": f"{identity.unit_name or host} ({identity.model})"
            }
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user confirm a discovered iDR, asking for its password if it has one."""
        errors: dict[str, str] = {}
        host = self._discovered_host
        # It may have been added by hand while this was waiting for an answer.
        self._async_abort_if_address_in_use(host)
        if user_input is not None:
            password = user_input.get(CONF_PASSWORD) or None
            if password is not None and not is_valid_password(password):
                errors[CONF_PASSWORD] = "invalid_password_chars"
            else:
                try:
                    identity = await _async_validate(host, DEFAULT_PORT, password)
                except IdrError as err:
                    errors["base"] = _error_key(err)
                    if isinstance(err, IdrAuthError):
                        self._needs_password = True
                else:
                    if identity.model not in IDR_MODELS:
                        return self.async_abort(reason="not_an_idr")
                    return self.async_create_entry(
                        title=identity.unit_name or host,
                        data={
                            CONF_HOST: host,
                            CONF_PORT: DEFAULT_PORT,
                            CONF_PASSWORD: password,
                        },
                    )

        if not self._needs_password:
            self._set_confirm_only()
        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=REAUTH_SCHEMA if self._needs_password else vol.Schema({}),
            errors=errors,
            # Only values that were checked: this text is rendered as Markdown, and
            # the unit name is whatever the device says it is.
            description_placeholders={"model": self._discovered_model, "host": host},
        )

    @callback
    def _async_entry_for_mac(self, mac: str) -> ConfigEntry | None:
        """Return the configured iDR with this MAC address, if there is one."""
        entries = self._async_current_entries(include_ignore=False)
        for entry in entries:
            if entry.unique_id == mac:
                return entry
        # Added by hand: the MAC address was learned later, see device.py.
        registry = dr.async_get(self.hass)
        connection = (dr.CONNECTION_NETWORK_MAC, mac)
        for entry in entries:
            for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
                if connection in device.connections:
                    return entry
        return None

    @callback
    def _async_update_known_entry(self, entry: ConfigEntry, mac: str, host: str) -> None:
        """Follow a configured iDR to its new IP address.

        A configured host name is left alone, as that keeps pointing at the iDR by
        itself. The entry's own update listener reloads it if the address changed.
        """
        data = dict(entry.data)
        if _is_ip_address(data[CONF_HOST]) and data[CONF_HOST] != host:
            _LOGGER.info("The iDR %s has a new IP address; following it", entry.title)
            data[CONF_HOST] = host
        self.hass.config_entries.async_update_entry(entry, data=data, unique_id=mac)

    @callback
    def _async_is_address_in_use(self, host: str) -> bool:
        """Return whether an iDR is already configured at this IP address."""
        for entry in self._async_current_entries(include_ignore=False):
            addresses = {entry.data[CONF_HOST]}
            if entry.state is ConfigEntryState.LOADED:
                addresses.add(entry.runtime_data.client.ip_address)
            if host in addresses:
                return True
        return False

    @callback
    def _async_abort_if_address_in_use(self, host: str) -> None:
        """Abort if an iDR is already configured at this IP address."""
        if self._async_is_address_in_use(host):
            raise AbortFlow("already_configured")

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle a reauth flow triggered by a rejected password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new password and verify it before updating the entry."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        if user_input is not None:
            host = reauth_entry.data[CONF_HOST]
            port = reauth_entry.data.get(CONF_PORT, DEFAULT_PORT)
            password = user_input[CONF_PASSWORD]
            if not is_valid_password(password):
                errors[CONF_PASSWORD] = "invalid_password_chars"
            else:
                try:
                    await _async_validate(host, port, password)
                except IdrError as err:
                    errors["base"] = _error_key(err)
            if not errors:
                self._async_update_and_reload(
                    reauth_entry, data={**reauth_entry.data, CONF_PASSWORD: password}
                )
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm", data_schema=REAUTH_SCHEMA, errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow changing the host, port or password of an existing entry."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()
        if user_input is not None:
            host, port, password, errors = _parse_connection_input(user_input)
            if not errors:
                try:
                    identity = await _async_validate(host, port, password)
                except IdrError as err:
                    errors["base"] = _error_key(err)
            if not errors:
                self._async_update_and_reload(
                    reconfigure_entry,
                    title=identity.unit_name or host,
                    data={CONF_HOST: host, CONF_PORT: port, CONF_PASSWORD: password},
                )
                return self.async_abort(reason="reconfigure_successful")

        suggested = {**reconfigure_entry.data}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, suggested),
            errors=errors,
        )

    @callback
    def _async_update_and_reload(self, entry: ConfigEntry, **changes: Any) -> None:
        """Save changes to an entry and make sure it's reloaded exactly once.

        A loaded entry reloads itself through its update listener when something
        changed. Saving the same settings again should still reconnect.
        """
        changed = self.hass.config_entries.async_update_entry(entry, **changes)
        if not changed or not entry.update_listeners:
            self.hass.config_entries.async_schedule_reload(entry.entry_id)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> IdrOptionsFlow:
        """Return the options flow for this integration."""
        return IdrOptionsFlow()


class IdrOptionsFlow(OptionsFlow):
    """Handle options: channel counts, groups/crosspoints, and the poll interval."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_INPUTS, default=current.get(CONF_INPUTS, DEFAULT_INPUTS)
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_CHANNELS, max=MAX_CHANNELS, mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_OUTPUTS, default=current.get(CONF_OUTPUTS, DEFAULT_OUTPUTS)
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_CHANNELS, max=MAX_CHANNELS, mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_GROUPS, default=current.get(CONF_GROUPS, False)
                ): BooleanSelector(),
                vol.Optional(
                    CONF_CROSSPOINTS, default=current.get(CONF_CROSSPOINTS, False)
                ): BooleanSelector(),
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL, mode=NumberSelectorMode.BOX
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
