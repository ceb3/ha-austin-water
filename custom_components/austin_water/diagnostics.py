"""Diagnostics support for WaterSmart."""

from typing import Any, cast

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import CONF_AUTH_SESSION
from .coordinator import WaterSmartUpdateCoordinator

TO_REDACT = {
    CONF_USERNAME,
    CONF_PASSWORD,
    # Logs in without a 2FA code, and diagnostics are often posted in public issues.
    CONF_AUTH_SESSION,
    # The title is "Austin Water (<email>)" and the unique id is the lowercased email.
    "title",
    "unique_id",
}


async def async_get_config_entry_diagnostics(  # noqa: RUF029
    hass: HomeAssistant,  # noqa: ARG001
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator: WaterSmartUpdateCoordinator = entry.runtime_data.coordinator

    return cast(
        "dict[str, Any]",
        async_redact_data(
            {
                "entry": entry.as_dict(),
                "data": coordinator.data,
            },
            TO_REDACT,
        ),
    )
