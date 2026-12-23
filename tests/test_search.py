"""Tests for finding an iDR when the user opens "Add integration"."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.allen_heath_idr import config_flow
from custom_components.allen_heath_idr.client import (
    IdrAuthError,
    IdrConnectionError,
    IdrIdentity,
    IdrProtocolError,
)
from custom_components.allen_heath_idr.const import DOMAIN
from custom_components.allen_heath_idr.search import (
    MAX_TARGETS,
    async_find_allen_heath_devices,
    search_targets,
)
from homeassistant.config_entries import SOURCE_USER, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.selector import SelectSelector

from .mock_idr import MockIdr

MAC = "00:04:c4:00:00:00"  # the example address in the iDR-8 manual
_VALIDATE = "custom_components.allen_heath_idr.config_flow._async_validate"


@pytest.fixture
async def idr() -> AsyncGenerator[MockIdr]:
    """A fake iDR on the port that the search uses."""
    server = MockIdr()
    await server.start()
    with patch.object(config_flow, "DEFAULT_PORT", server.port):
        yield server
    await server.stop()


async def _open(hass: HomeAssistant) -> ConfigFlowResult:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


def _choices(result: ConfigFlowResult) -> dict[str, str]:
    """Return the label per address in the list, or nothing if there is no list."""
    field = result["data_schema"].schema[CONF_HOST]
    if not isinstance(field, SelectSelector):
        return {}
    return {option["value"]: option["label"] for option in field.config["options"]}


def _suggested(result: ConfigFlowResult) -> dict[str, Any]:
    return {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }


# --- Where to search ---------------------------------------------------------------


def test_search_targets_are_the_own_network() -> None:
    """Every address of a normal home network, except Home Assistant's own."""
    targets = search_targets(["192.168.7.20/24"])
    assert len(targets) == 253
    assert targets[0] == "192.168.7.1"
    assert targets[-1] == "192.168.7.254"
    assert "192.168.7.20" not in targets


@pytest.mark.parametrize(
    "interface",
    ["8.8.8.8/24", "127.0.0.1/8", "169.254.3.4/16", "fd00::1/64", "nonsense", ""],
)
def test_search_never_leaves_the_private_network(interface: str) -> None:
    """Public, loopback, self-assigned and IPv6 networks aren't searched."""
    assert search_targets([interface]) == []


def test_search_is_limited() -> None:
    """A very large network is narrowed down, and the total has a maximum."""
    targets = search_targets(["10.1.2.3/8"])
    assert len(targets) == 253
    assert all(target.startswith("10.1.2.") for target in targets)
    assert len(search_targets([f"10.0.{i}.1/24" for i in range(9)])) == MAX_TARGETS
    twice = search_targets(["192.168.7.20/24", "192.168.7.21/24"])
    assert len(twice) == len(set(twice)) == 252


async def test_find_allen_heath_devices() -> None:
    """One connection attempt per address; the ARP cache tells which ones matter."""
    opened: list[tuple[str, int]] = []

    async def _refused(host: str, port: int, **kwargs: Any) -> Any:
        opened.append((host, port))
        raise ConnectionRefusedError

    table = {
        "192.168.7.2": MAC,
        "192.168.7.3": "02:00:00:00:00:01",  # another brand
        "192.168.9.9": "00:04:c4:00:00:09",  # in the cache, but in another network
    }
    with (
        patch.object(asyncio, "open_connection", _refused),
        patch("custom_components.allen_heath_idr.search.read_arp_table", return_value=table),
    ):
        found = await async_find_allen_heath_devices(["192.168.7.1/29"])
    assert found == {"192.168.7.2": MAC}
    assert sorted(opened) == [(f"192.168.7.{i}", 9) for i in range(2, 7)]


# --- The "Add integration" window ----------------------------------------------------


async def test_found_idr_is_added_with_one_click(
    hass: HomeAssistant, found_devices: AsyncMock, idr: MockIdr
) -> None:
    """The iDR is in the list by name and already selected."""
    found_devices.return_value = {"127.0.0.1": MAC}
    result = await _open(hass)
    assert _choices(result) == {"127.0.0.1": "Studio iDR (iDR8) - 127.0.0.1"}
    assert _suggested(result) == {CONF_HOST: "127.0.0.1"}
    assert result["description_placeholders"] == {"found": "1"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: idr.port}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Studio iDR"
    assert result["result"].unique_id == MAC

    # The next time, it's no longer in the list.
    assert _choices(await _open(hass)) == {}


async def test_only_real_idrs_are_listed(hass: HomeAssistant, found_devices: AsyncMock) -> None:
    """Other Allen & Heath devices are left out; a password doesn't hide an iDR."""
    answers = {
        "192.0.2.1": IdrIdentity(model="iDR4", unit_name="Foyer"),
        "192.0.2.2": IdrIdentity(model="iDR", unit_name="Mixer"),
        "192.0.2.3": IdrConnectionError("refused"),
        "192.0.2.4": IdrProtocolError("nonsense"),
        "192.0.2.5": IdrAuthError("password"),
        "192.0.2.6": IdrIdentity(model="iDR8", unit_name=""),
    }
    found_devices.return_value = {host: f"00:04:c4:00:00:0{host[-1]}" for host in answers}

    async def _answer(host: str, port: int, password: str | None) -> IdrIdentity:
        if isinstance(answers[host], Exception):
            raise answers[host]
        return answers[host]

    with patch(_VALIDATE, _answer):
        assert _choices(await _open(hass)) == {
            "192.0.2.1": "Foyer (iDR4) - 192.0.2.1",
            "192.0.2.5": "iDR - 192.0.2.5",
            "192.0.2.6": "iDR (iDR8) - 192.0.2.6",
        }


async def test_configured_idr_is_not_listed_or_contacted(
    hass: HomeAssistant, found_devices: AsyncMock
) -> None:
    """What is already in Home Assistant doesn't show up again."""
    MockConfigEntry(
        domain=DOMAIN, unique_id=MAC, data={CONF_HOST: "idr.example", CONF_PORT: 23}
    ).add_to_hass(hass)
    MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "192.0.2.2", CONF_PORT: 23}).add_to_hass(hass)
    found_devices.return_value = {"192.0.2.1": MAC, "192.0.2.2": "00:04:c4:00:00:02"}
    with patch(_VALIDATE, AsyncMock()) as validate:
        assert _choices(await _open(hass)) == {}
    validate.assert_not_awaited()


async def test_typed_address_and_error(
    hass: HomeAssistant, found_devices: AsyncMock, idr: MockIdr
) -> None:
    """Another address can still be typed; an error keeps it, but not the password."""
    found_devices.return_value = {"127.0.0.1": MAC}
    result = await _open(hass)
    with patch(_VALIDATE, AsyncMock(side_effect=IdrConnectionError("refused"))):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.9", CONF_PORT: 2323, CONF_PASSWORD: "secret"}
        )
    assert result["errors"] == {"base": "cannot_connect"}
    assert _suggested(result) == {CONF_HOST: "192.0.2.9", CONF_PORT: 2323}
    found_devices.assert_awaited_once()  # an error doesn't start a new search

    identity = IdrIdentity(model="iDR8", unit_name="Elsewhere")
    with patch(_VALIDATE, AsyncMock(return_value=identity)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.9", CONF_PORT: 2323}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id is None  # its MAC address isn't known yet


async def test_search_uses_home_assistants_own_networks(
    hass: HomeAssistant, found_devices: AsyncMock
) -> None:
    """The networks come from Home Assistant's settings; switched-off ones are skipped."""

    def _adapter(address: str, enabled: bool) -> dict[str, Any]:
        return {"enabled": enabled, "ipv4": [{"address": address, "network_prefix": 24}]}

    with patch(
        "homeassistant.components.network.async_get_adapters",
        AsyncMock(return_value=[_adapter("192.0.2.1", True), _adapter("198.51.100.1", False)]),
    ):
        assert _choices(await _open(hass)) == {}
    found_devices.assert_awaited_once_with(["192.0.2.1/24"])
