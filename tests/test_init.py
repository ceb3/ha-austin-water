"""Test component setup."""

from datetime import timedelta
from unittest.mock import ANY, MagicMock, patch

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

import custom_components.austin_water
from custom_components.austin_water.client import Requires2FAError
from custom_components.austin_water.const import DEFAULT_SCAN_INTERVAL, DOMAIN
from custom_components.austin_water.statistics import statistic_id_for


async def test_async_setup(hass: HomeAssistant):
    """Test the component gets setup."""
    assert await async_setup_component(hass, DOMAIN, {}) is True


@pytest.mark.asyncio
async def test_remove_entry_clears_statistics(hass: HomeAssistant, init_integration):
    """Removing the config entry clears the external statistics series."""
    entry = init_integration

    mock_recorder = MagicMock()
    with patch(
        "custom_components.austin_water.statistics.get_instance",
        return_value=mock_recorder,
    ):
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()

    mock_recorder.async_clear_statistics.assert_called_once_with(
        [statistic_id_for(entry.entry_id)]
    )


async def test_setup_hands_the_saved_session_to_the_client(
    hass: HomeAssistant, mock_config_entry, mock_watersmart_client
):
    """The auth_session saved at setup lets every login skip 2FA."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    client_class = custom_components.austin_water.WaterSmartClient
    client_class.assert_called_once_with(
        "test@home-assistant.io",
        "Passw0rd",
        session=ANY,
        auth_session="saved_cookie",
    )


async def test_setup_without_a_saved_session(
    hass: HomeAssistant, mock_watersmart_client
):
    """Accounts without 2FA have no auth_session to pass."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="plain@home-assistant.io",
        data={"username": "plain@home-assistant.io", "password": "Passw0rd"},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    client_class = custom_components.austin_water.WaterSmartClient
    assert client_class.call_args.kwargs["auth_session"] is None


def reauth_flows(hass: HomeAssistant, entry):
    return [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == config_entries.SOURCE_REAUTH
        and flow["context"]["entry_id"] == entry.entry_id
    ]


async def test_2fa_demand_at_setup_starts_reauth(
    hass: HomeAssistant, mock_config_entry, mock_watersmart_client
):
    """An expired session means the user must enter a new code."""
    mock_watersmart_client.async_get_hourly_data.side_effect = Requires2FAError()
    mock_config_entry.add_to_hass(hass)

    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    assert len(reauth_flows(hass, mock_config_entry)) == 1


async def test_2fa_demand_while_running_starts_reauth_and_stops_polling(
    hass: HomeAssistant, init_integration, mock_watersmart_client, freezer
):
    """Every login at the verify page emails a code, so polling must stop."""
    entry = init_integration
    calls_after_setup = mock_watersmart_client.async_get_hourly_data.await_count
    mock_watersmart_client.async_get_hourly_data.side_effect = Requires2FAError()

    for _ in range(4):
        freezer.tick(DEFAULT_SCAN_INTERVAL + timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    assert len(reauth_flows(hass, entry)) == 1
    assert (
        mock_watersmart_client.async_get_hourly_data.await_count
        == calls_after_setup + 1
    )


async def test_each_account_gets_its_own_session(
    hass: HomeAssistant, mock_watersmart_client
):
    """A shared cookie jar would let one account's login overwrite another's."""
    entries = [
        MockConfigEntry(
            domain=DOMAIN,
            unique_id=name,
            data={"username": name, "password": "Passw0rd"},
        )
        for name in ("one@home-assistant.io", "two@home-assistant.io")
    ]
    for entry in entries:
        entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entries[0].entry_id)
    await hass.async_block_till_done()

    client_class = custom_components.austin_water.WaterSmartClient
    sessions = [call.kwargs["session"] for call in client_class.call_args_list]

    assert len(sessions) == 2
    assert sessions[0] is not sessions[1]
    assert all(s is not async_get_clientsession(hass) for s in sessions)
