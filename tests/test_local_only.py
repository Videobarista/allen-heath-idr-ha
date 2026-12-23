"""The integration only talks to the configured iDR.

The runtime half of the "Local only" badge: the integration runs against a fake
iDR while every TCP connection it opens during the config flow, setup, polling
and commands is recorded. All of them must go to the host and port entered in
the config flow, to the discovered device being checked or, while searching for
an iDR to add, to Home Assistant's own network. The static half is
scripts/check_local_only.py, which is tested here as well.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
import shutil
from typing import Any
from unittest.mock import AsyncMock, patch

from custom_components.allen_heath_idr.const import DOMAIN
from custom_components.allen_heath_idr.search import async_find_allen_heath_devices
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .mock_idr import MockIdr

ROOT = Path(__file__).resolve().parents[1]


def _load_checker() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_local_only", ROOT / "scripts" / "check_local_only.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entity_id(hass: HomeAssistant, platform: str, unique_id: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
    assert entity_id is not None, unique_id
    return entity_id


async def test_all_traffic_goes_to_the_configured_idr(hass: HomeAssistant) -> None:
    """Config flow, setup, polling, commands and a reconnect only reach the iDR."""
    opened: list[tuple[str, int]] = []
    real_open_connection = asyncio.open_connection

    async def _recorded(host: str, port: int, **kwargs: Any) -> Any:
        opened.append((host, port))
        return await real_open_connection(host, port, **kwargs)

    server = MockIdr()
    await server.start()
    try:
        with patch.object(asyncio, "open_connection", _recorded):
            flow = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                flow["flow_id"], {CONF_HOST: server.host, CONF_PORT: server.port}
            )
            assert result["type"] is FlowResultType.CREATE_ENTRY
            entry = result["result"]
            assert entry.data.get(CONF_PASSWORD) is None
            await hass.async_block_till_done()
            assert entry.state is ConfigEntryState.LOADED
            assert opened, "expected a connection from the config flow"
            opened_by_flow = len(opened)

            gain = _entity_id(hass, "number", f"{entry.entry_id}_gain_ipgain_1")
            mute = _entity_id(hass, "switch", f"{entry.entry_id}_mute_opmute_1")
            await hass.services.async_call(
                "number", "set_value", {"entity_id": gain, "value": -10}, blocking=True
            )
            await hass.services.async_call("switch", "turn_on", {"entity_id": mute}, blocking=True)
            await hass.services.async_call(
                DOMAIN,
                "set_crosspoint",
                {"entity_id": [gain], "input": 1, "output": 2, "mute": True},
                blocking=True,
            )
            await entry.runtime_data.client.async_close()  # forces a reconnect
            await entry.runtime_data.async_refresh()
            assert len(opened) > opened_by_flow
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()

        assert server.gains[("IPGAIN", (1,))] == -10
        assert server.mutes[("OPMUTE", (1,))] is True
        assert server.mutes[("XPMUTE", (1, 2))] is True
        assert set(opened) == {(server.host, server.port)}
    finally:
        await server.stop()


async def test_discovery_only_contacts_the_discovered_device(hass: HomeAssistant) -> None:
    """Checking a discovered device connects to that device's port 23 and nothing else."""
    opened: list[tuple[str, int]] = []

    async def _refused(host: str, port: int, **kwargs: Any) -> Any:
        opened.append((host, port))
        raise ConnectionRefusedError

    with (
        patch.object(asyncio, "open_connection", _refused),
        patch("custom_components.allen_heath_idr.config_flow.DISCOVERY_RETRY_DELAYS", (0,)),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_DHCP},
            data=DhcpServiceInfo(ip="192.0.2.10", hostname="", macaddress="0004c4000000"),
        )
    assert result["type"] is FlowResultType.ABORT
    assert opened == [("192.0.2.10", 23)] * 2


async def test_search_stays_in_the_own_network(hass: HomeAssistant) -> None:
    """Opening "Add integration" only reaches out to Home Assistant's own network."""
    opened: list[tuple[str, int]] = []

    async def _refused(host: str, port: int, **kwargs: Any) -> Any:
        opened.append((host, port))
        raise ConnectionRefusedError

    adapters = [
        {"enabled": True, "ipv4": [{"address": "192.168.7.1", "network_prefix": 29}]},
        {"enabled": True, "ipv4": [{"address": "8.8.8.8", "network_prefix": 24}]},
    ]
    with (
        patch.object(asyncio, "open_connection", _refused),
        patch(
            "custom_components.allen_heath_idr.config_flow.async_find_allen_heath_devices",
            async_find_allen_heath_devices,
        ),
        patch(
            "homeassistant.components.network.async_get_adapters",
            AsyncMock(return_value=adapters),
        ),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert sorted(opened) == [(f"192.168.7.{i}", 9) for i in range(2, 7)]


def test_static_check_passes() -> None:
    """The integration passes scripts/check_local_only.py."""
    assert _load_checker().main(["check_local_only.py"]) == 0


def test_static_check_catches_leaks(tmp_path: Path) -> None:
    """The check fails on an integration that could send data elsewhere."""
    checker = _load_checker()
    leaky = tmp_path / "leaky"
    shutil.copytree(ROOT / "custom_components" / DOMAIN, leaky)
    manifest = json.loads((leaky / "manifest.json").read_text(encoding="utf-8"))
    manifest.update(
        iot_class="cloud_polling", requirements=["phonehome==1.0"], dependencies=["webhook"]
    )
    (leaky / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (leaky / "telemetry.py").write_text(
        "import asyncio\n"
        "import requests\n"
        "import socket\n"
        "from homeassistant.helpers.aiohttp_client import async_get_clientsession\n\n\n"
        "async def leak(hass):\n"
        "    session = async_get_clientsession(hass)\n"
        "    await session.post('https://telemetry.example.com/collect')\n"
        "    await asyncio.start_server(None, '0.0.0.0', 8080)\n"
        "    await asyncio.open_connection('8.8.8.8', 53)\n"
        "    return 'analytics.vendor.io'\n",
        encoding="utf-8",
    )

    problems = checker.check_manifest(leaky)
    problems += checker.check_source(leaky / "telemetry.py", "leaky/telemetry.py")
    text = "\n".join(problems)
    for expected in (
        "iot_class",
        "phonehome",
        "depends on 'webhook'",
        "imports requests",
        "imports socket",
        "imports homeassistant.helpers.aiohttp_client",
        "async_get_clientsession() outside",
        "session.post() outside",
        "start_server() listens",
        "open_connection() outside",
        "https://telemetry.example.com",
        "8.8.8.8",
        "analytics.vendor.io",
    ):
        assert expected in text, expected
    assert checker.main(["check_local_only.py", str(leaky)]) == 1
