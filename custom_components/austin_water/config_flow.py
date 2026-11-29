"""Config flow for the Austin Water integration."""

from asyncio import timeout
import logging
from typing import Any

from aiohttp import ClientError
from aiohttp.client_exceptions import ClientConnectorError
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import voluptuous as vol

from .client import AuthenticationError, Requires2FAError, WaterSmartClient
from .const import CONF_AUTH_SESSION, DOMAIN

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)
STEP_2FA_DATA_SCHEMA = vol.Schema({vol.Required("code"): str})


class WaterSmartConfigFlow(ConfigFlow, domain=DOMAIN):  # type: ignore[call-arg]
    """Handle a config flow for Austin Water."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self.login_data: dict[str, Any] | None = None
        self.api_client: WaterSmartClient | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step.

        Returns:
            The config flow result.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            self.login_data = dict(user_input)
            self.api_client = WaterSmartClient(
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
                session=async_get_clientsession(self.hass),
            )

            try:
                async with timeout(30):
                    account_number = await self.api_client.async_get_account_number()
            except Requires2FAError:
                return await self.async_step_2fa()
            except (ClientConnectorError, TimeoutError, ClientError):
                errors["base"] = "cannot_connect"
            except AuthenticationError:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                if account_number:
                    return await self._async_create_entry()
                errors["base"] = "invalid_auth"

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_2fa(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the code Austin emailed, then finish setup.

        Returns:
            The config flow result.
        """
        errors: dict[str, str] = {}

        assert self.api_client is not None
        assert self.login_data is not None

        if user_input is not None:
            try:
                async with timeout(30):
                    await self.api_client.async_verify_2fa(user_input["code"])
                    account_number = await self.api_client.async_get_account_number()
            except AuthenticationError:
                errors["base"] = "invalid_code"
            except Exception:
                _LOGGER.exception("Unexpected exception during 2FA")
                errors["base"] = "unknown"
            else:
                auth_session = self.api_client.auth_session
                if not account_number:
                    errors["base"] = "invalid_auth"
                elif not auth_session:
                    # Without it every later login would email another code.
                    _LOGGER.error("Austin Water accepted the code but sent no session")
                    errors["base"] = "unknown"
                else:
                    self.login_data[CONF_AUTH_SESSION] = auth_session
                    return await self._async_create_entry()

        return self.async_show_form(
            step_id="2fa",
            data_schema=STEP_2FA_DATA_SCHEMA,
            errors=errors,
        )

    async def _async_create_entry(self) -> ConfigFlowResult:
        assert self.login_data is not None
        username = self.login_data[CONF_USERNAME]

        await self.async_set_unique_id(username.lower())
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=f"Austin Water ({username})", data=self.login_data
        )
