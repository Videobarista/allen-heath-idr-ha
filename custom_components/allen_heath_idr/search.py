"""Find Allen & Heath devices on Home Assistant's own network.

An iDR with a fixed IP address never announces itself, so Home Assistant can't
discover it. This search runs only when the user opens "Add integration".

It works on MAC addresses, which the operating system looks up by itself for
every address it's asked to connect to. So each address gets one connection
attempt on port 9 ("discard", which nothing uses): no data is sent and no
device's services are touched. What matters is the ARP cache afterwards: it
shows which addresses belong to Allen & Heath devices. Only those are then
asked, on port 23, whether they're an iDR; see config_flow.py.

This module has no Home Assistant dependency.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
import ipaddress
import logging
from typing import Final

from .mac_address import read_arp_table

_LOGGER = logging.getLogger(__name__)

#: Start of every MAC address that Allen & Heath hands out.
ALLEN_HEATH_MAC_PREFIX: Final = "00:04:c4:"

#: Most addresses to search. This also stays well below the number of entries the
#: Linux ARP cache holds (1024), which the rest of the system needs too.
MAX_TARGETS: Final = 512
_CONCURRENCY: Final = 128
_KNOCK_PORT: Final = 9
_KNOCK_TIMEOUT: Final = 0.8


def search_targets(interfaces: Iterable[str]) -> list[str]:
    """Return the addresses to search, given Home Assistant's own ("address/prefix").

    Only private IPv4 networks count. Of a network with more than ``MAX_TARGETS``
    addresses, only the part (/24) that Home Assistant itself is in is searched.
    """
    own: set[str] = set()
    targets: dict[str, None] = {}  # a dict keeps the order and drops duplicates
    for text in interfaces:
        try:
            interface = ipaddress.IPv4Interface(text)
        except ValueError:
            continue
        network = interface.network
        if not network.is_private or network.is_loopback or network.is_link_local:
            continue
        own.add(str(interface.ip))
        if network.num_addresses > MAX_TARGETS:
            network = ipaddress.IPv4Interface(f"{interface.ip}/24").network
        targets.update(dict.fromkeys(str(host) for host in network.hosts()))
    return [target for target in targets if target not in own][:MAX_TARGETS]


async def async_find_allen_heath_devices(interfaces: Iterable[str]) -> dict[str, str]:
    """Return the MAC address per IP address of the Allen & Heath devices found."""
    targets = search_targets(interfaces)
    slots = asyncio.Semaphore(_CONCURRENCY)

    async def _knock(host: str) -> None:
        async with slots:
            try:
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(host, _KNOCK_PORT), _KNOCK_TIMEOUT
                )
            except (OSError, TimeoutError):
                return  # expected: only the ARP lookup that this caused matters
            writer.close()

    await asyncio.gather(*(_knock(host) for host in targets))
    table = await asyncio.to_thread(read_arp_table)
    found = {
        host: table[host]
        for host in targets
        if table.get(host, "").startswith(ALLEN_HEATH_MAC_PREFIX)
    }
    _LOGGER.debug(
        "Searched %d addresses, found %d Allen & Heath device(s)", len(targets), len(found)
    )
    return found
