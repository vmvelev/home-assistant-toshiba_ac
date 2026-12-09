"""Platform for sensor integration."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
import logging

from toshiba_ac_community.device import (
    ToshibaAcDevice,
    ToshibaAcDeviceEnergyConsumption,
)

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfTemperature,
)
from homeassistant.helpers.typing import StateType

from .const import DOMAIN
from .entity import (
    ToshibaAcEntity,
    ToshibaAcHeartbeatEntity,
    ToshibaAcStateEntity,
    supports_heartbeat,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(kw_only=True)
class ToshibaHeartbeatSensorDescription(SensorEntityDescription):
    """Describe a sensor for one value of the device's heartbeat."""

    # Field of toshiba_ac_community's ToshibaAcHeartbeat
    heartbeat_attr: str


_HEARTBEAT_SENSOR_DESCRIPTIONS: Sequence[ToshibaHeartbeatSensorDescription] = [
    ToshibaHeartbeatSensorDescription(
        key="indoor_fan_speed",
        translation_key="indoor_fan_speed",
        icon="mdi:fan",
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        heartbeat_attr="indoor_fan_rpm",
    ),
    ToshibaHeartbeatSensorDescription(
        key="indoor_coil_temperature",
        translation_key="indoor_coil_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        heartbeat_attr="indoor_coil_temperature",
    ),
    ToshibaHeartbeatSensorDescription(
        key="compressor_frequency",
        translation_key="compressor_frequency",
        icon="mdi:sine-wave",
        device_class=SensorDeviceClass.FREQUENCY,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        heartbeat_attr="compressor_frequency",
    ),
    ToshibaHeartbeatSensorDescription(
        # Raw cduIac value; its unit is not known, so none is claimed.
        key="compressor_current",
        translation_key="compressor_current",
        icon="mdi:current-ac",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        heartbeat_attr="compressor_current",
    ),
    ToshibaHeartbeatSensorDescription(
        key="discharge_temperature",
        translation_key="discharge_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        heartbeat_attr="discharge_temperature",
    ),
]


async def async_setup_entry(hass, config_entry, async_add_devices):
    """Add sensor entities for passed config_entry in HA."""
    device_manager = hass.data[DOMAIN][config_entry.entry_id]
    new_entities = []

    devices: list[ToshibaAcDevice] = await device_manager.get_devices()
    for device in devices:
        if device.supported.ac_energy_report:
            new_entities.append(ToshibaPowerSensor(device))
        else:
            _LOGGER.debug(
                "AC device %s does not support energy monitoring", device.name
            )

        # Temperature sensors - outdoor value may be None when outdoor unit is off
        new_entities.append(ToshibaTempSensor(device, "indoor_temperature"))
        new_entities.append(ToshibaTempSensor(device, "outdoor_temperature"))

        if supports_heartbeat(device):
            new_entities.extend(
                ToshibaHeartbeatSensor(device, description)
                for description in _HEARTBEAT_SENSOR_DESCRIPTIONS
            )
        else:
            _LOGGER.debug(
                "toshiba-ac-community does not keep heartbeat values, "
                "no diagnostic sensors for %s",
                device.name,
            )

    if new_entities:
        _LOGGER.info("Adding %d sensor entities", len(new_entities))
        async_add_devices(new_entities)


class ToshibaPowerSensor(ToshibaAcEntity, SensorEntity):
    """Provides a Toshiba Sensors."""

    _attr_native_unit_of_measurement = UnitOfEnergy.WATT_HOUR
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL
    _ac_energy_consumption: ToshibaAcDeviceEnergyConsumption | None = None

    def __init__(self, toshiba_device: ToshibaAcDevice):
        """Initialize the sensor."""
        super().__init__(toshiba_device)
        self._attr_unique_id = f"{self._device.ac_unique_id}_sensor"
        self._attr_name = f"{self._device.name} Energy Consumption"

    def _update_energy_consumption(self) -> None:
        """Read the latest energy consumption from the device."""
        self._ac_energy_consumption = self._device.ac_energy_consumption
        self._attr_last_reset = (
            self._ac_energy_consumption.since if self._ac_energy_consumption else None
        )

    async def state_changed(self, _dev: ToshibaAcDevice):
        """Call if we need to change the HA state."""
        self._update_energy_consumption()
        self.async_write_ha_state()

    async def async_added_to_hass(self):
        """Run when this Entity has been added to HA."""
        # Importantly for a push integration, the module that will be getting updates
        # needs to notify HA of changes. The dummy device has a registercallback
        # method, so to this we add the 'self.async_write_ha_state' method, to be
        # called where ever there are changes.
        # The call back registration is done once this entity is registered with HA
        # (rather than in the __init__)
        # self._device.register_callback(self.async_write_ha_state)
        self._device.on_energy_consumption_changed_callback.add(self.state_changed)
        # The manager starts fetching energy as soon as it discovers the devices.
        # Synchronize here in case that first update happened before this entity
        # registered its callback.
        self._update_energy_consumption()

    async def async_will_remove_from_hass(self):
        """Entity being removed from hass."""
        # The opposite of async_added_to_hass. Remove any registered call backs here.
        # self._device.remove_callback(self.async_write_ha_state)
        self._device.on_energy_consumption_changed_callback.remove(self.state_changed)

    @property
    def native_value(self) -> StateType | date | datetime:
        """Return the value reported by the sensor."""
        if self._ac_energy_consumption:
            return self._ac_energy_consumption.energy_wh
        return None


class ToshibaTempSensor(ToshibaAcStateEntity, SensorEntity):
    """Provides a Toshiba Temperature Sensors."""

    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_has_entity_name = True

    def __init__(self, device: ToshibaAcDevice, key: str):
        """Initialize the sensor for the given temperature (indoor_temperature or outdoor_temperature)."""
        super().__init__(device)
        self._key = key
        self._attr_unique_id = f"{device.ac_unique_id}_{key}"
        self._attr_translation_key = key

    @property
    def _temperature(self) -> int | None:
        return getattr(self._device, f"ac_{self._key}")

    @property
    def available(self) -> bool:
        """Return True if sensor is available."""
        if self._temperature is None:
            return False
        return super().available

    @property
    def native_value(self) -> int | None:
        """Return the value reported by the sensor."""
        return self._temperature


class ToshibaHeartbeatSensor(ToshibaAcHeartbeatEntity, SensorEntity):
    """Diagnostic sensor for one value of the device's heartbeat.

    Unknown until the first heartbeat arrives, and while the unit reports
    "no data" for the value (e.g. outdoor values while the outdoor unit idles).
    """

    _attr_has_entity_name = True
    entity_description: ToshibaHeartbeatSensorDescription

    def __init__(
        self,
        device: ToshibaAcDevice,
        entity_description: ToshibaHeartbeatSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(device)
        self.entity_description = entity_description
        self._attr_unique_id = f"{device.ac_unique_id}_{entity_description.key}"

    @property
    def native_value(self) -> int | None:
        """Return the value of the latest heartbeat."""
        heartbeat = self._device.ac_heartbeat
        if heartbeat is None:
            return None
        return getattr(heartbeat, self.entity_description.heartbeat_attr)

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        """Return when the latest heartbeat arrived, so stale values can be spotted."""
        heartbeat = self._device.ac_heartbeat
        if heartbeat is None:
            return None
        return {"heartbeat_received_at": heartbeat.received_at.isoformat()}
