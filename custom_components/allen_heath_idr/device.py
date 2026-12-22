"""Keep the iDR's page in Home Assistant's device registry in step with the unit."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .client import GENERIC_MODEL
from .const import DOMAIN
from .coordinator import IdrCoordinator
from .mac_address import lookup_mac_address

_LOGGER = logging.getLogger(__name__)


@callback
def async_track_device_details(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: IdrCoordinator
) -> None:
    """Complete the device page each time the iDR comes online.

    The exact model and the MAC address are only known once Home Assistant has
    talked to the unit, which may be long after setup: the iDR is often still
    switched off when Home Assistant starts. Checking once per "back online"
    is enough, as neither changes while the connection is up.
    """
    up_to_date = False

    @callback
    def _async_check() -> None:
        nonlocal up_to_date
        if coordinator.data is None or not coordinator.data.online:
            up_to_date = False
            return
        if not up_to_date:
            up_to_date = True
            entry.async_create_task(
                hass,
                _async_update_device(hass, entry, coordinator),
                "allen_heath_idr device details",
            )

    entry.async_on_unload(coordinator.async_add_listener(_async_check))
    _async_check()


def _find_device(hass: HomeAssistant, entry: ConfigEntry) -> dr.DeviceEntry | None:
    """Return the registry entry of this config entry's iDR."""
    identifier = (DOMAIN, entry.entry_id)
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if identifier in device.identifiers:
            return device
    return None


async def _async_update_device(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: IdrCoordinator
) -> None:
    """Write the model and MAC address to the device registry, if they changed."""
    ip_address = coordinator.client.ip_address
    mac = (
        await hass.async_add_executor_job(lookup_mac_address, ip_address)
        if ip_address is not None
        else None
    )
    if (device := _find_device(hass, entry)) is None:
        return
    registry = dr.async_get(hass)

    model = coordinator.client.model
    if model not in (GENERIC_MODEL, device.model):
        registry.async_update_device(device.id, model=model)

    if mac is None:
        return
    # Replace a previous MAC address rather than adding to it: the entry may
    # have been pointed at another iDR, or the unit may have been swapped.
    connections = {
        connection
        for connection in device.connections
        if connection[0] != dr.CONNECTION_NETWORK_MAC
    } | {(dr.CONNECTION_NETWORK_MAC, mac)}
    if connections == device.connections:
        return
    try:
        registry.async_update_device(device.id, new_connections=connections)
    except dr.DeviceConnectionCollisionError:
        # Older Home Assistant versions allow a MAC address on one device only, so
        # a router integration may already have claimed it. The error text holds
        # the address and the other device; neither belongs in a log that may end
        # up in an issue report.
        _LOGGER.info(
            "The iDR's MAC address already belongs to another device in Home "
            "Assistant, so it isn't shown on the iDR's own device page"
        )
