"""The WaterSmart integration."""

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.typing import ConfigType

from .client import WaterSmartClient
from .const import CONF_AUTH_SESSION, DOMAIN
from .coordinator import WaterSmartUpdateCoordinator
from .services import async_setup_services
from .statistics import clear as clear_statistics
from .types import WaterSmartConfigEntry, WaterSmartData

PLATFORMS: list[Platform] = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(  # noqa: RUF029
    hass: HomeAssistant,
    config: ConfigType,  # noqa: ARG001
) -> bool:
    """Set up WaterSmart services.

    Returns:
        If the setup was successful.
    """

    async_setup_services(hass)

    return True


async def async_setup_entry(hass: HomeAssistant, entry: WaterSmartConfigEntry) -> bool:
    """Set up WaterSmart from a config entry.

    Returns:
        If the setup was successful.
    """

    username: str = entry.data[CONF_USERNAME]
    password: str = entry.data[CONF_PASSWORD]
    auth_session: str | None = entry.data.get(CONF_AUTH_SESSION)

    session = async_create_clientsession(hass)
    watersmart = WaterSmartClient(
        username, password, session=session, auth_session=auth_session
    )

    coordinator = WaterSmartUpdateCoordinator(
        hass,
        watersmart,
        username,
        config_entry=entry,
    )

    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = WaterSmartData(
        coordinator=coordinator,
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = entry.runtime_data

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: WaterSmartConfigEntry) -> bool:
    """Unload a config entry.

    Returns:
        If the unload was successful.
    """
    return bool(await hass.config_entries.async_unload_platforms(entry, PLATFORMS))


async def async_remove_entry(  # noqa: RUF029
    hass: HomeAssistant, entry: WaterSmartConfigEntry
) -> None:
    """Clear the integration's external statistics series on entry removal."""
    clear_statistics(hass, entry)
