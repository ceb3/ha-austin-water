"""Test the Austin Water config flow."""

from unittest.mock import patch

from homeassistant import config_entries, setup
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.austin_water.client import AuthenticationError, Requires2FAError
from custom_components.austin_water.const import DOMAIN

CREDENTIALS = {"username": "test@home-assistant.io", "password": "Passw0rd"}


async def start_flow(hass: HomeAssistant):
    await setup.async_setup_component(hass, "persistent_notification", {})
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_form_has_no_host_field(hass: HomeAssistant):
    """The portal address is fixed, so the form only asks for the login."""
    result = await start_flow(hass)

    assert result["type"] == "form"
    assert result["errors"] == {}
    assert set(result["data_schema"].schema) == {"username", "password"}


async def test_successful_flow(hass: HomeAssistant, mock_watersmart_client):
    """Create the entry directly when the account has no 2FA."""

    mock_watersmart_client.async_get_account_number.return_value = "123456"
    mock_watersmart_client.auth_session = None

    result = await start_flow(hass)

    with patch(
        "custom_components.austin_water.async_setup_entry",
        return_value=True,
    ) as mock_setup_entry:
        configured_result = await hass.config_entries.flow.async_configure(
            result["flow_id"], CREDENTIALS
        )

    assert configured_result["type"] == "create_entry"
    assert configured_result["title"] == "Austin Water (test@home-assistant.io)"
    assert configured_result["data"] == CREDENTIALS
    await hass.async_block_till_done()
    assert len(mock_setup_entry.mock_calls) == 1


async def test_successful_2fa_flow(hass: HomeAssistant, mock_watersmart_client):
    """Ask for the emailed code, then keep only the auth_session value."""
    mock_watersmart_client.async_get_account_number.side_effect = [
        Requires2FAError(),
        "123456",
    ]
    mock_watersmart_client.auth_session = "saved_cookie"

    result = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )

    assert result["type"] == "form"
    assert result["step_id"] == "2fa"
    mock_watersmart_client.async_verify_2fa.assert_not_called()

    with patch(
        "custom_components.austin_water.async_setup_entry",
        return_value=True,
    ) as mock_setup_entry:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )

    mock_watersmart_client.async_verify_2fa.assert_awaited_once_with("123456")
    assert result["type"] == "create_entry"
    assert result["title"] == "Austin Water (test@home-assistant.io)"
    assert result["data"] == {**CREDENTIALS, "auth_session": "saved_cookie"}

    await hass.async_block_till_done()
    assert len(mock_setup_entry.mock_calls) == 1


async def test_2fa_wrong_code_asks_again(hass: HomeAssistant, mock_watersmart_client):
    """A rejected or expired code stays on the code form with a clear error."""
    mock_watersmart_client.async_get_account_number.side_effect = Requires2FAError()
    mock_watersmart_client.async_verify_2fa.side_effect = AuthenticationError(
        ["Your code has expired. A new code has been sent."]
    )

    result = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"code": "wrong_code"}
    )

    assert result["type"] == "form"
    assert result["step_id"] == "2fa"
    assert result["errors"] == {"base": "invalid_code"}


async def test_2fa_unknown_error(hass: HomeAssistant, mock_watersmart_client):
    mock_watersmart_client.async_get_account_number.side_effect = Requires2FAError()
    mock_watersmart_client.async_verify_2fa.side_effect = Exception(
        "Something went wrong"
    )

    result = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"code": "123456"}
    )

    assert result["type"] == "form"
    assert result["step_id"] == "2fa"
    assert result["errors"] == {"base": "unknown"}


async def test_2fa_without_a_session_cookie_creates_no_entry(
    hass: HomeAssistant, mock_watersmart_client
):
    """Without auth_session every later login would email a new code."""
    mock_watersmart_client.async_get_account_number.side_effect = [
        Requires2FAError(),
        "123456",
    ]
    mock_watersmart_client.auth_session = None

    result = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"code": "123456"}
    )

    assert result["type"] == "form"
    assert result["step_id"] == "2fa"
    assert result["errors"] == {"base": "unknown"}


async def test_2fa_no_account_number(hass: HomeAssistant, mock_watersmart_client):
    """A code that works but shows no account is treated as invalid auth."""
    mock_watersmart_client.async_get_account_number.side_effect = [
        Requires2FAError(),
        None,
    ]
    mock_watersmart_client.auth_session = "saved_cookie"

    result = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"code": "123456"}
    )

    assert result["type"] == "form"
    assert result["step_id"] == "2fa"
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.parametrize(
    ("side_effect", "expected_errors"),
    [
        (None, {"base": "invalid_auth"}),
        (TimeoutError("timeout"), {"base": "cannot_connect"}),
        (AuthenticationError(["invalid credentials"]), {"base": "invalid_auth"}),
        (Exception("unknown error"), {"base": "unknown"}),
    ],
    ids=["no_account_number", "client_timeout", "auth_error", "unknown_error"],
)
async def test_error(
    hass: HomeAssistant,
    mock_watersmart_client,
    side_effect,
    expected_errors,
):
    """Test we get the form with errors on initial authentication."""

    mock_watersmart_client.async_get_account_number.return_value = None
    mock_watersmart_client.async_get_account_number.side_effect = side_effect

    result = await start_flow(hass)

    with patch(
        "custom_components.austin_water.async_setup_entry",
        return_value=True,
    ) as mock_setup_entry:
        configured_result = await hass.config_entries.flow.async_configure(
            result["flow_id"], CREDENTIALS
        )

    assert "title" not in configured_result
    assert "data" not in configured_result

    assert configured_result["type"] == "form"
    assert configured_result["errors"] == expected_errors
    await hass.async_block_till_done()
    assert len(mock_setup_entry.mock_calls) == 0


async def test_same_account_cannot_be_added_twice(
    hass: HomeAssistant, mock_watersmart_client
):
    MockConfigEntry(
        domain=DOMAIN, unique_id="test@home-assistant.io", data=CREDENTIALS
    ).add_to_hass(hass)
    mock_watersmart_client.auth_session = None

    result = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**CREDENTIALS, "username": "Test@Home-Assistant.io"}
    )

    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"
