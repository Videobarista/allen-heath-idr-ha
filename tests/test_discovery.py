"""Tests for automatic discovery through Home Assistant's DHCP integration."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Generator
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest_socket

from custom_components.allen_heath_idr import config_flow
from custom_components.allen_heath_idr.client import IdrConnectionError, IdrIdentity
from custom_components.allen_heath_idr.const import DOMAIN
from homeassistant.config_entries import (
    SOURCE_DHCP,
    SOURCE_IGNORE,
    SOURCE_USER,
    ConfigEntryState,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.discovery_flow import DiscoveryKey
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.loader import async_get_dhcp

from .mock_idr import MockIdr

MAC = "00:04:c4:00:00:00"  # the example address in the iDR-8 manual
DHCP_KEY = DiscoveryKey(domain="dhcp", key="0004c4000000", version=1)
_VALIDATE = "custom_components.allen_heath_idr.config_flow._async_validate"
_LOOKUP = "custom_components.allen_heath_idr.device.lookup_mac_address"
_RETRIES = "custom_components.allen_heath_idr.coordinator.CONNECT_RETRY_ATTEMPTS"


@pytest.fixture(autouse=True)
def fast_retries() -> Generator[None]:
    """Three quick retries instead of half a minute."""
    with patch.object(config_flow, "DISCOVERY_RETRY_DELAYS", (0, 0, 0)):
        yield


@pytest.fixture
async def idr() -> AsyncGenerator[MockIdr]:
    """A fake iDR on the port that discovery uses."""
    server = MockIdr()
    await server.start()
    with patch.object(config_flow, "DEFAULT_PORT", server.port):
        yield server
    await server.stop()


async def _discover(hass: HomeAssistant, ip_address: str = "127.0.0.1") -> ConfigFlowResult:
    """Report an Allen & Heath device the way Home Assistant does."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_DHCP, "discovery_key": DHCP_KEY},
        data=DhcpServiceInfo(ip=ip_address, hostname="", macaddress="0004c4000000"),
    )
    await hass.async_block_till_done()
    return result


def _title(hass: HomeAssistant) -> str:
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    return flow["context"]["title_placeholders"]["name"]


def _entry(host: str, **kwargs) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Studio iDR",
        data={CONF_HOST: host, CONF_PORT: 23, CONF_PASSWORD: None},
        **kwargs,
    )


def _add_device(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Register the device with its MAC address, as device.py does once it's online."""
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        connections={(dr.CONNECTION_NETWORK_MAC, MAC)},
    )


async def test_home_assistant_watches_for_the_idr(hass: HomeAssistant) -> None:
    """The manifest asks for Allen & Heath's MAC addresses and for known iDRs."""
    matchers = [m for m in await async_get_dhcp(hass) if m["domain"] == DOMAIN]
    assert {"domain": DOMAIN, "macaddress": "0004C4*"} in matchers
    assert {"domain": DOMAIN, "registered_devices": True} in matchers


# --- A new iDR -------------------------------------------------------------------


async def test_new_idr_is_offered_and_added(hass: HomeAssistant, idr: MockIdr) -> None:
    """A discovered iDR is offered by name and added with one click."""
    result = await _discover(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"
    assert result["description_placeholders"] == {"model": "iDR8", "host": "127.0.0.1"}
    assert not result["data_schema"].schema  # nothing to fill in
    assert _title(hass) == "Studio iDR (iDR8)"

    with patch(_LOOKUP, return_value=MAC):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Studio iDR"
    assert result["data"] == {
        CONF_HOST: "127.0.0.1",
        CONF_PORT: idr.port,
        CONF_PASSWORD: None,
    }
    entry = result["result"]
    assert entry.unique_id == MAC
    assert entry.state is ConfigEntryState.LOADED

    # Seen again: it's configured now.
    result = await _discover(hass)
    assert result["reason"] == "already_configured"


async def test_idr_that_is_still_starting_up(hass: HomeAssistant, idr: MockIdr) -> None:
    """The iDR asks for its address before it answers on its control port."""
    idr.drop_next_connection = True
    result = await _discover(hass)
    assert result["type"] is FlowResultType.FORM
    assert idr.connection_count == 2


async def test_device_that_never_answers(hass: HomeAssistant) -> None:
    """A device without an open control port is dropped quietly after a few tries."""
    with patch(_VALIDATE, AsyncMock(side_effect=IdrConnectionError("refused"))) as validate:
        result = await _discover(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"
    assert validate.await_count == 4
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


@pytest.mark.parametrize("prompt", ["Mixer", "[iDR8](https:)", "iDR80"])
async def test_other_allen_heath_device_is_not_offered(
    hass: HomeAssistant, idr: MockIdr, prompt: str
) -> None:
    """Other products can share the MAC address range; only an iDR prompt counts."""
    idr.model = prompt
    result = await _discover(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_an_idr"


async def test_device_that_sends_garbage_is_not_offered(hass: HomeAssistant, idr: MockIdr) -> None:
    """Something that floods the connection isn't an iDR, and isn't retried."""
    idr.raw_banner = b"x" * 5000
    result = await _discover(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_an_idr"
    assert idr.connection_count == 1


async def test_idr_with_a_password(hass: HomeAssistant, idr: MockIdr) -> None:
    """The password is only asked for when the iDR wants one."""
    idr.password = "secret"
    result = await _discover(hass)
    assert result["type"] is FlowResultType.FORM
    assert CONF_PASSWORD in result["data_schema"].schema
    assert _title(hass) == "iDR (127.0.0.1)"
    flow_id = result["flow_id"]

    for password, errors in (
        ("wrong", {"base": "invalid_auth"}),
        ("two\rlines", {CONF_PASSWORD: "invalid_password_chars"}),
    ):
        result = await hass.config_entries.flow.async_configure(flow_id, {CONF_PASSWORD: password})
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == errors

    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_PASSWORD: "secret"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PASSWORD] == "secret"


async def test_password_device_that_is_not_an_idr(hass: HomeAssistant, idr: MockIdr) -> None:
    """Something else behind a password prompt is still refused once it's open."""
    idr.password = "secret"
    idr.model = "Mixer"
    result = await _discover(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "secret"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_an_idr"


async def test_idr_switched_off_before_confirming(hass: HomeAssistant, idr: MockIdr) -> None:
    """The offer stays open with a clear error, and works once the iDR is back."""
    result = await _discover(hass)
    port = idr.port
    await idr.stop()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    await idr.start(port)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_added_by_hand_in_the_meantime(hass: HomeAssistant, idr: MockIdr) -> None:
    """Confirming an old offer doesn't add the same iDR twice."""
    offer = await _discover(hass)
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: idr.port}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY

    result = await hass.config_entries.flow.async_configure(offer["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_ignored_idr_stays_ignored(hass: HomeAssistant) -> None:
    """An iDR the user chose to ignore isn't offered, or even contacted, again."""
    MockConfigEntry(domain=DOMAIN, unique_id=MAC, source=SOURCE_IGNORE).add_to_hass(hass)
    with patch(_VALIDATE, AsyncMock()) as validate:
        result = await _discover(hass)
    assert result["reason"] == "already_configured"
    validate.assert_not_awaited()


# --- An iDR that is already configured ----------------------------------------------


async def test_configured_idr_is_followed_to_its_new_address(hass: HomeAssistant) -> None:
    """A new IP address from the router ends up in the configuration by itself."""
    entry = _entry("192.0.2.10")
    entry.add_to_hass(hass)
    _add_device(hass, entry)
    with patch(_VALIDATE, AsyncMock()) as validate:
        result = await _discover(hass, "192.0.2.77")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data == {CONF_HOST: "192.0.2.77", CONF_PORT: 23, CONF_PASSWORD: None}
    validate.assert_not_awaited()

    # From now on Home Assistant knows it by its MAC address, and remembers that it
    # was discovered: that makes it offer the iDR again after it has been removed.
    assert entry.unique_id == MAC
    assert entry.discovery_keys == {"dhcp": (DHCP_KEY,)}


async def test_new_address_reconnects(hass: HomeAssistant, idr: MockIdr) -> None:
    """A running entry reloads and connects to the new address."""
    pytest_socket.socket_allow_hosts(["127.0.0.1", "127.0.0.2"])
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "127.0.0.2", CONF_PORT: idr.port, CONF_PASSWORD: None},
    )
    entry.add_to_hass(hass)
    _add_device(hass, entry)
    with patch(_RETRIES, 1):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data.is_offline

        await _discover(hass)
        assert entry.state is ConfigEntryState.LOADED
        assert entry.data[CONF_HOST] == "127.0.0.1"
        assert entry.runtime_data.data.online


async def test_seeing_a_known_idr_does_not_interrupt_it(hass: HomeAssistant, idr: MockIdr) -> None:
    """Same address, nothing to do: the connection isn't dropped for bookkeeping."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "127.0.0.1", CONF_PORT: idr.port, CONF_PASSWORD: None},
    )
    entry.add_to_hass(hass)
    with patch(_LOOKUP, return_value=MAC):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data
    connections = idr.connection_count

    result = await _discover(hass)
    assert result["reason"] == "already_configured"
    assert entry.unique_id == MAC
    assert entry.discovery_keys == {"dhcp": (DHCP_KEY,)}
    assert entry.runtime_data is coordinator
    assert idr.connection_count == connections


async def test_configured_host_name_is_kept(hass: HomeAssistant) -> None:
    """A host name keeps working by itself and isn't replaced by an address."""
    entry = _entry("idr.example")
    entry.add_to_hass(hass)
    _add_device(hass, entry)
    result = await _discover(hass, "192.0.2.77")
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "idr.example"


async def test_configured_address_without_known_mac(hass: HomeAssistant) -> None:
    """An iDR that hasn't been online since the update is recognised by its address."""
    entry = _entry("192.0.2.10")
    entry.add_to_hass(hass)
    with patch(_VALIDATE, AsyncMock()) as validate:
        result = await _discover(hass, "192.0.2.10")
    assert result["reason"] == "already_configured"
    validate.assert_not_awaited()


async def test_second_idr_is_offered_next_to_the_first(hass: HomeAssistant) -> None:
    """One configured iDR doesn't hide another one."""
    entry = _entry("192.0.2.10", unique_id="00:04:c4:00:00:01")
    entry.add_to_hass(hass)
    identity = IdrIdentity(model="iDR4", unit_name="Foyer")
    with patch(_VALIDATE, AsyncMock(return_value=identity)):
        result = await _discover(hass, "192.0.2.11")
    assert result["type"] is FlowResultType.FORM
    assert _title(hass) == "Foyer (iDR4)"
    assert entry.data[CONF_HOST] == "192.0.2.10"
