"""Tests for the device page: IP address, MAC address and model."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
import logging
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.allen_heath_idr import mac_address
from custom_components.allen_heath_idr.client import IdrClient
from custom_components.allen_heath_idr.const import DOMAIN
from custom_components.allen_heath_idr.mac_address import lookup_mac_address, parse_arp_table
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .mock_idr import MockIdr

_RETRIES = "custom_components.allen_heath_idr.coordinator.CONNECT_RETRY_ATTEMPTS"
_LOOKUP = "custom_components.allen_heath_idr.device.lookup_mac_address"
MAC = "02:00:00:00:00:01"  # locally administered: never a real product's address
OTHER_MAC = "02:00:00:00:00:02"

_ARP_HEADER = "IP address       HW type     Flags       HW address            Mask     Device\n"


def _arp_line(ip_address: str, flags: str, mac: str) -> str:
    return f"{ip_address:<16} 0x1         {flags:<11} {mac}     *        eth0\n"


@pytest.fixture
def lookup() -> Generator:
    """Pretend the ARP cache knows the fake iDR."""
    with patch(_LOOKUP, return_value=MAC) as mock:
        yield mock


def _entry(host: str, port: int) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Studio iDR",
        data={CONF_HOST: host, CONF_PORT: port, CONF_PASSWORD: None},
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    with patch(_RETRIES, 1):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    with patch(_RETRIES, 1):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()


def _device(hass: HomeAssistant, entry: MockConfigEntry) -> dr.DeviceEntry:
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return device


def _macs(device: dr.DeviceEntry) -> set[str]:
    return {value for kind, value in device.connections if kind == dr.CONNECTION_NETWORK_MAC}


def _ip_state(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_ip_address"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state


# --- Reading the ARP cache ---------------------------------------------------


def test_parse_arp_table() -> None:
    """Every known address is returned, with its MAC address in lower case."""
    text = (
        _ARP_HEADER
        + _arp_line("192.0.2.25", "0x2", OTHER_MAC)
        + _arp_line("192.0.2.2", "0x2", MAC.upper())
    )
    assert parse_arp_table(text) == {"192.0.2.2": MAC, "192.0.2.25": OTHER_MAC}


@pytest.mark.parametrize(
    ("flags", "mac"),
    [
        ("0x0", MAC),  # incomplete: the device never answered
        ("0x2", "00:00:00:00:00:00"),
        ("0x2", "ff:ff:ff:ff:ff:ff"),
        ("0x2", "not-a-mac"),
        ("garbage", MAC),
    ],
)
def test_parse_arp_table_ignores_unusable_entries(flags: str, mac: str) -> None:
    """Incomplete, placeholder and malformed entries give no address."""
    assert parse_arp_table(_ARP_HEADER + _arp_line("192.0.2.2", flags, mac)) == {}


@pytest.mark.parametrize("text", ["", "\n", _ARP_HEADER, _ARP_HEADER + "192.0.2.2 0x1\n"])
def test_parse_arp_table_survives_short_input(text: str) -> None:
    """An empty table or a truncated line is simply "not found"."""
    assert parse_arp_table(text) == {}


def test_lookup_reads_the_table(tmp_path: Path) -> None:
    """The lookup reads the table; a system without one gives no address, no error."""
    table = tmp_path / "arp"
    with patch.object(mac_address, "ARP_TABLE", table):
        assert lookup_mac_address("192.0.2.2") is None
        table.write_text(_ARP_HEADER + _arp_line("192.0.2.2", "0x2", MAC))
        assert lookup_mac_address("192.0.2.2") == MAC
        assert lookup_mac_address("192.0.2.22") is None


# --- MAC address and model on the device page ---------------------------------


async def test_mac_address_and_model_on_the_device(hass: HomeAssistant, lookup) -> None:
    """A reachable iDR gets its MAC address and exact model, looked up once."""
    server = MockIdr()
    await server.start()
    try:
        entry = _entry(server.host, server.port)
        await _setup(hass, entry)

        device = _device(hass, entry)
        assert _macs(device) == {MAC}
        assert device.model == "iDR8"

        await _poll(hass, entry)
        lookup.assert_called_once_with(server.host)  # not again on every poll
    finally:
        await server.stop()


async def test_device_without_known_mac_address(hass: HomeAssistant, lookup) -> None:
    """An iDR behind a router isn't in the ARP cache: no MAC address, no problem."""
    lookup.return_value = None
    server = MockIdr()
    await server.start()
    try:
        entry = _entry(server.host, server.port)
        await _setup(hass, entry)
        assert _macs(_device(hass, entry)) == set()
        assert _device(hass, entry).model == "iDR8"
    finally:
        await server.stop()


async def test_details_follow_when_the_idr_is_switched_on_later(
    hass: HomeAssistant, lookup
) -> None:
    """Home Assistant started with the iDR off: model and MAC arrive once it's on."""
    server = MockIdr()
    await server.start()
    port = server.port
    await server.stop()

    entry = _entry(server.host, port)
    await _setup(hass, entry)
    assert _macs(_device(hass, entry)) == set()
    lookup.assert_not_called()

    await server.start(port)
    try:
        await _poll(hass, entry)
        device = _device(hass, entry)
        assert _macs(device) == {MAC}
        assert device.model == "iDR8"
    finally:
        await server.stop()


async def test_restart_with_the_idr_off_keeps_the_details(hass: HomeAssistant, lookup) -> None:
    """A Home Assistant restart while the iDR is off keeps the known model and MAC."""
    server = MockIdr()
    await server.start()
    port = server.port
    entry = _entry(server.host, port)
    await _setup(hass, entry)
    await server.stop()

    with patch(_RETRIES, 1):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.runtime_data.is_offline
    device = _device(hass, entry)
    assert device.model == "iDR8"
    assert _macs(device) == {MAC}

    await server.start(port)
    try:
        await _poll(hass, entry)  # back online with the same details: nothing to change
        assert _device(hass, entry) is device
    finally:
        await server.stop()


async def test_swapped_unit_replaces_the_details(hass: HomeAssistant, lookup) -> None:
    """Another iDR at the same address replaces the MAC address and model."""
    server = MockIdr()
    await server.start()
    port = server.port
    entry = _entry(server.host, port)
    await _setup(hass, entry)

    await server.stop()
    await _poll(hass, entry)
    server.model = "iDR4"
    lookup.return_value = OTHER_MAC
    await server.start(port)
    try:
        await _poll(hass, entry)
        device = _device(hass, entry)
        assert _macs(device) == {OTHER_MAC}
        assert device.model == "iDR4"
    finally:
        await server.stop()


async def test_mac_address_claimed_by_another_integration(
    hass: HomeAssistant, lookup, caplog: pytest.LogCaptureFixture
) -> None:
    """A router integration that already registered the MAC address is no problem.

    Older Home Assistant versions then refuse it on a second device; newer ones
    show it on both. Either way nothing fails and the address isn't logged.
    """
    router = MockConfigEntry(domain="router")
    router.add_to_hass(hass)
    other = dr.async_get(hass).async_get_or_create(
        config_entry_id=router.entry_id, connections={(dr.CONNECTION_NETWORK_MAC, MAC)}
    )
    server = MockIdr()
    await server.start()
    try:
        entry = _entry(server.host, server.port)
        with caplog.at_level(logging.DEBUG, logger="custom_components.allen_heath_idr"):
            await _setup(hass, entry)
    finally:
        await server.stop()

    device = _device(hass, entry)
    assert device.id != other.id
    assert device.model == "iDR8"
    records = [r for r in caplog.records if r.name.startswith("custom_components.allen_heath_idr")]
    refused = any("already belongs to another device" in r.getMessage() for r in records)
    assert refused or _macs(device) == {MAC}
    assert not [r for r in records if r.levelno >= logging.WARNING]
    assert not [r for r in records if MAC in r.getMessage()]


# --- IP address sensor ----------------------------------------------------------


async def test_ip_address_stays_visible_while_offline(hass: HomeAssistant, lookup) -> None:
    """The IP address is still shown when the iDR is off, unlike its readings."""
    server = MockIdr()
    await server.start()
    entry = _entry(server.host, server.port)
    await _setup(hass, entry)
    assert _ip_state(hass, entry) == "127.0.0.1"

    await server.stop()
    await _poll(hass, entry)
    assert entry.runtime_data.is_offline
    assert _ip_state(hass, entry) == "127.0.0.1"


async def test_ip_address_behind_a_host_name(hass: HomeAssistant, lookup) -> None:
    """With a host name configured, the address appears after the first connection."""
    server = MockIdr()
    await server.start()
    port = server.port
    await server.stop()

    real_open_connection = asyncio.open_connection

    async def _resolve(host: str, port: int, **kwargs: Any) -> Any:
        # Resolved here, so the test doesn't depend on the DNS of the computer it runs
        # on ("localhost", for instance, may or may not mean IPv6 as well).
        assert host == "idr.example"
        return await real_open_connection(server.host, port, **kwargs)

    with patch.object(asyncio, "open_connection", _resolve):
        entry = _entry("idr.example", port)
        await _setup(hass, entry)
        assert _ip_state(hass, entry) == "unknown"

        await server.start(port)
        try:
            await _poll(hass, entry)
            assert _ip_state(hass, entry) == "127.0.0.1"
            lookup.assert_called_once_with("127.0.0.1")  # the address, not the host name
        finally:
            await server.stop()


@pytest.mark.parametrize(
    ("host", "expected"), [("192.0.2.5", "192.0.2.5"), ("idr.example", None), ("", None)]
)
def test_client_ip_address_before_connecting(host: str, expected: str | None) -> None:
    """A configured address is known right away, a host name isn't resolved for it."""
    assert IdrClient(host).ip_address == expected
