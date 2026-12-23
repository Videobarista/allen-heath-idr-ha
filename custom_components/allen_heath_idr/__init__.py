"""The Allen & Heath iDR integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from .client import IdrClient, strip_unit_name_label
from .const import DEFAULT_PORT, DOMAIN
from .coordinator import IdrCoordinator, IdrOptions
from .device import async_track_device_details
from .sensor import SENSOR_DESCRIPTIONS
from .services import async_register_services

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SENSOR, Platform.SWITCH]

type IdrConfigEntry = ConfigEntry[IdrCoordinator]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the Allen & Heath iDR integration (registers services once)."""
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: IdrConfigEntry) -> bool:
    """Set up an iDR config entry.

    Setup never waits on the device being reachable: the iDR is commonly
    switched off at the wall when Home Assistant starts, so this does a
    best-effort first poll and then always finishes setting up the config
    entry regardless of the result. The coordinator keeps polling and
    retrying on its normal schedule in the background; entities report
    themselves unavailable until the first successful poll lands.
    """
    # Versions 1.2.0 to 1.5.0 named new entries "Unit Name : Foyer" instead of "Foyer".
    if (title := strip_unit_name_label(entry.title)) and title != entry.title:
        hass.config_entries.async_update_entry(entry, title=title)

    integration = await async_get_integration(hass, DOMAIN)
    client = IdrClient(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        entry.data.get(CONF_PASSWORD),
    )

    coordinator = IdrCoordinator(
        hass, entry, client, str(integration.version) if integration.version else "unknown"
    )
    await coordinator.async_refresh()

    entry.runtime_data = coordinator
    _async_remove_stale_entities(hass, entry, coordinator.options)

    loaded_with = _settings(entry)

    async def _async_reload_if_changed(hass: HomeAssistant, entry: IdrConfigEntry) -> None:
        """Reload the entry when its settings changed.

        Home Assistant also calls this for its own bookkeeping, such as noting
        that the iDR was seen on the network; that shouldn't drop the connection.
        """
        if _settings(entry) != loaded_with:
            await hass.config_entries.async_reload(entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(_async_reload_if_changed))

    async def _async_close_on_stop(event: Event) -> None:
        """Close the device connection gracefully when Home Assistant stops.

        Home Assistant does not unload config entries on shutdown, so without
        this the Telnet session would only end when the process exits, without
        the iDR ever getting a proper goodbye.
        """
        await client.async_shutdown()

    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _async_close_on_stop))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # After the platforms: they create the device this fills in.
    async_track_device_details(hass, entry, coordinator)
    return True


def _settings(entry: IdrConfigEntry) -> dict[str, Any]:
    """Return everything the integration runs with; the title names the device."""
    return {"title": entry.title, "data": dict(entry.data), "options": dict(entry.options)}


def _expected_unique_ids(entry_id: str, options: IdrOptions) -> set[str]:
    """Return the unique_id of every entity the current options create."""
    keys = {"preset", *(description.key for description in SENSOR_DESCRIPTIONS)}
    keys.update(f"gain_{key.unique_suffix}" for key in options.gain_keys())
    keys.update(f"mute_{key.unique_suffix}" for key in options.mute_keys())
    return {f"{entry_id}_{key}" for key in keys}


def _async_remove_stale_entities(
    hass: HomeAssistant, entry: IdrConfigEntry, options: IdrOptions
) -> None:
    """Remove registry entries this entry no longer provides.

    That happens when channel counts are lowered or crosspoints/groups are
    switched off in the options, and for entities left behind by older
    versions. Without this they'd linger on the device page as unavailable.
    """
    expected = _expected_unique_ids(entry.entry_id, options)
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if registry_entry.unique_id not in expected:
            _LOGGER.debug("Removing stale entity %s", registry_entry.entity_id)
            registry.async_remove(registry_entry.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: IdrConfigEntry) -> bool:
    """Unload an iDR config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.client.async_close()
    return unload_ok
