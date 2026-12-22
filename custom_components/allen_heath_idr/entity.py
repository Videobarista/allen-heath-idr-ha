"""Base entity for the Allen & Heath iDR integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import GENERIC_MODEL
from .const import DOMAIN, MANUFACTURER
from .coordinator import IdrCoordinator


class IdrEntity(CoordinatorEntity[IdrCoordinator]):
    """Base class for all Allen & Heath iDR entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: IdrCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        # While the iDR is still switched off its exact model isn't known yet: leave
        # the model out then, so the one Home Assistant already has is kept.
        # device.py completes it (and the MAC address) once the iDR is online.
        model = coordinator.client.model
        optional = {} if model == GENERIC_MODEL else {"model": model}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            manufacturer=MANUFACTURER,
            name=self._device_name,
            **optional,
        )

    @property
    def _device_name(self) -> str:
        """Return the best known unit name.

        Before the first successful poll ``coordinator.data`` is ``None``
        (the device may simply be switched off at the time), so this falls
        back to the config entry title, which was set to the unit's name
        when the integration was first configured.
        """
        if self.coordinator.data is not None:
            return self.coordinator.data.unit_name
        return self.coordinator.config_entry.title

    @property
    def available(self) -> bool:
        """Return whether this entity's reading is currently available.

        False while the iDR is unreachable (e.g. switched off at the wall),
        so the entity reports unavailable rather than the whole config entry
        failing to set up.
        """
        data = self.coordinator.data
        return super().available and data is not None and data.online
