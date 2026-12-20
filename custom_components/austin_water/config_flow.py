"""Config flow for the Austin Water integration."""

from asyncio import timeout
from collections.abc import Mapping
import logging
from typing import Any

from aiohttp import ClientError
from aiohttp.client_exceptions import ClientConnectorError
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .client import AuthenticationError, Requires2FAError, WaterSmartClient
from .const import CONF_AUTH_SESSION, DOMAIN

_LOGGER = logging.getLogger(__name__)

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
    }
)
STEP_REAUTH_DATA_SCHEMA = vol.Schema({vol.Optional(CONF_PASSWORD): PASSWORD_SELECTOR})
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
                session=async_create_clientsession(self.hass),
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

        if user_input is not None:
            errors = await self._async_verify_code(user_input["code"])
            if not errors:
                return await self._async_create_entry()

        return self.async_show_form(
            step_id="2fa",
            data_schema=STEP_2FA_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],  # noqa: ARG002
    ) -> ConfigFlowResult:
        """Start re-authentication when the saved Austin session has expired.

        Returns:
            The config flow result.
        """
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Log in again, which makes Austin email a new code.

        Nothing is sent until the user submits this form, so a reauth prompt
        left sitting on the screen never causes emails.

        Returns:
            The config flow result.
        """
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            # The stale auth_session is left out on purpose: sending it with the
            # login is what lets a login skip 2FA.
            self.login_data = {
                CONF_USERNAME: entry.data[CONF_USERNAME],
                CONF_PASSWORD: user_input.get(CONF_PASSWORD)
                or entry.data[CONF_PASSWORD],
            }
            self.api_client = WaterSmartClient(
                self.login_data[CONF_USERNAME],
                self.login_data[CONF_PASSWORD],
                session=async_create_clientsession(self.hass),
            )

            try:
                async with timeout(30):
                    account_number = await self.api_client.async_get_account_number()
            except Requires2FAError:
                return await self.async_step_reauth_2fa()
            except (ClientConnectorError, TimeoutError, ClientError):
                errors["base"] = "cannot_connect"
            except AuthenticationError:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                if account_number:
                    return self._async_finish_reauth()
                errors["base"] = "invalid_auth"

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_DATA_SCHEMA,
            errors=errors,
            description_placeholders={"username": entry.data[CONF_USERNAME]},
        )

    async def async_step_reauth_2fa(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the emailed code and save the new session.

        Returns:
            The config flow result.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = await self._async_verify_code(user_input["code"])
            if not errors:
                return self._async_finish_reauth()

        return self.async_show_form(
            step_id="reauth_2fa",
            data_schema=STEP_2FA_DATA_SCHEMA,
            errors=errors,
        )

    async def _async_verify_code(self, code: str) -> dict[str, str]:
        """Submit the code and keep the portal's session for later logins.

        Returns:
            Form errors, empty when the code was accepted and the session saved.
        """
        assert self.api_client is not None
        assert self.login_data is not None

        try:
            async with timeout(30):
                await self.api_client.async_verify_2fa(code)
                account_number = await self.api_client.async_get_account_number()
        except AuthenticationError:
            return {"base": "invalid_code"}
        except Exception:
            _LOGGER.exception("Unexpected exception during 2FA")
            return {"base": "unknown"}

        if not account_number:
            return {"base": "invalid_auth"}

        auth_session = self.api_client.auth_session
        if not auth_session:
            # Without it every later login would email another code.
            _LOGGER.error("Austin Water accepted the code but sent no session")
            return {"base": "unknown"}

        self.login_data[CONF_AUTH_SESSION] = auth_session
        return {}

    def _async_finish_reauth(self) -> ConfigFlowResult:
        assert self.login_data is not None
        assert self.api_client is not None
        auth_session = self.api_client.auth_session
        data = {k: v for k, v in self.login_data.items() if k != CONF_AUTH_SESSION}
        if auth_session:
            data[CONF_AUTH_SESSION] = auth_session

        return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)

    async def _async_create_entry(self) -> ConfigFlowResult:
        assert self.login_data is not None
        username = self.login_data[CONF_USERNAME]

        await self.async_set_unique_id(username.lower())
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=f"Austin Water ({username})", data=self.login_data
        )
