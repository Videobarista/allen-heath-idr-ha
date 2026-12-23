"""Look up the MAC address of the iDR in the ARP cache of the Home Assistant host.

The iDR's Telnet protocol has no command to read its MAC address. Once Home
Assistant has talked to the unit, the operating system knows the address
anyway: it is in the ARP cache that Linux shows in ``/proc/net/arp``. Nothing
is sent to the iDR, or to anything else, to find it.

The cache only holds devices in the same network segment. An iDR in another
VLAN or subnet is reached through a router and has no entry of its own, so the
lookup finds nothing (never the router's address). The same goes for systems
without ``/proc/net/arp``. The device page then simply shows no MAC address.

This module has no Home Assistant dependency.
"""

from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Final

_LOGGER = logging.getLogger(__name__)

ARP_TABLE: Final = Path("/proc/net/arp")

#: Flag of an entry whose MAC address is known (ATF_COM in the Linux headers).
_ARP_COMPLETE: Final = 0x2
_HEX_FLAGS: Final = re.compile(r"0x[0-9a-fA-F]+")
_MAC_ADDRESS: Final = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")
_PLACEHOLDER_MACS: Final = frozenset({"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"})


def parse_arp_table(text: str) -> dict[str, str]:
    """Return the MAC address per IP address in the text of ``/proc/net/arp``.

    The file has a header line, then one line per entry with the columns IP
    address, HW type, flags, HW address, mask and device.
    """
    table: dict[str, str] = {}
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4:
            continue
        ip_address, flags, mac = fields[0], fields[2], fields[3].lower()
        if not _HEX_FLAGS.fullmatch(flags) or not int(flags, 16) & _ARP_COMPLETE:
            continue
        if _MAC_ADDRESS.fullmatch(mac) and mac not in _PLACEHOLDER_MACS:
            table.setdefault(ip_address, mac)
    return table


def read_arp_table() -> dict[str, str]:
    """Return the MAC address per IP address in the ARP cache. Blocking."""
    try:
        text = ARP_TABLE.read_text(encoding="ascii", errors="replace")
    except OSError as err:
        _LOGGER.debug("No ARP cache to read MAC addresses from: %s", err)
        return {}
    return parse_arp_table(text)


def lookup_mac_address(ip_address: str) -> str | None:
    """Return the MAC address of ``ip_address``, if the ARP cache has it. Blocking."""
    return read_arp_table().get(ip_address)
