"""Test client."""

from unittest.mock import ANY, AsyncMock, call

from homeassistant.core import HomeAssistant
import pytest
from yarl import URL

from custom_components.austin_water.client import (
    AuthenticationError,
    InvalidAccountNumberError,
    Requires2FAError,
    ScrapeError,
    WaterSmartClient,
)

PORTAL = "https://austintx.watersmart.com"
VERIFY_URL = f"{PORTAL}/index.php/welcome/verify"
LOGIN_URL = f"{PORTAL}/index.php/welcome/login?forceEmail=1"


def make_client(**kwargs: str | None) -> WaterSmartClient:
    return WaterSmartClient(
        username=kwargs.pop("username", "test@home-assistant.io"),
        password=kwargs.pop("password", "Passw0rd"),
        **kwargs,
    )


async def test_init_with_auth_session(hass: HomeAssistant):
    """The saved auth_session cookie is bound to the Austin portal's domain."""
    client = make_client(auth_session="test_cookie")

    cookies = list(client._session.cookie_jar)
    assert len(cookies) == 1
    assert cookies[0].key == "auth_session"
    assert cookies[0].value == "test_cookie"
    assert cookies[0]["domain"] == "austintx.watersmart.com"
    assert client.auth_session == "test_cookie"

    await client._session.close()


async def test_auth_session_is_none_without_cookie(hass: HomeAssistant):
    client = make_client()

    assert client.auth_session is None

    await client._session.close()


async def test_auth_session_ignores_cookies_for_other_sites(hass: HomeAssistant):
    """Home Assistant's shared session holds other sites' cookies; never use them."""
    client = make_client()
    client._session.cookie_jar.update_cookies(
        {"auth_session": "someone-elses"}, response_url=URL("https://example.com/")
    )

    assert client.auth_session is None

    await client._session.close()


async def test_login_success(hass: HomeAssistant, mock_aiohttp_session, fixture_loader):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html
    )

    client = make_client()

    await client.async_get_account_number()

    mock_aiohttp_session.post.assert_has_calls(
        [
            call(
                LOGIN_URL,
                data={
                    "token": "",
                    "email": "test@home-assistant.io",
                    "password": "Passw0rd",
                },
                headers=ANY,
            ),
        ]
    )
    mock_aiohttp_session.get.assert_not_called()


async def test_login_sends_browser_headers(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    """Portals/WAFs may reject non-browser clients; login POST must look like a browser."""
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html
    )

    client = make_client()

    await client.async_get_account_number()

    _, kwargs = mock_aiohttp_session.post.call_args
    headers = kwargs["headers"]
    assert headers["User-Agent"].startswith("Mozilla/5.0")
    assert "Accept" in headers
    assert "Accept-Language" in headers


async def test_hourly_data_sends_browser_headers(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    """The data request must also look like a browser for a consistent auth flow."""
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html
    )
    mock_aiohttp_session.get.return_value.text.return_value = (
        fixture_loader.realtime_api_response_json
    )

    client = make_client()
    await client.async_get_hourly_data()

    _, kwargs = mock_aiohttp_session.get.call_args_list[-1]
    assert kwargs["headers"]["User-Agent"].startswith("Mozilla/5.0")


async def test_login_success_with_refreshtoken(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    resp1 = AsyncMock()
    resp1.url = URL(f"{PORTAL}/index.php/welcome/login")
    resp1.text.return_value = fixture_loader.login_refreshtoken_html
    resp2 = AsyncMock()
    resp2.url = URL(f"{PORTAL}/index.php/home/index")
    resp2.text.return_value = fixture_loader.login_success_html
    mock_aiohttp_session.post.side_effect = [resp1, resp2]

    client = make_client()

    await client.async_get_account_number()

    assert mock_aiohttp_session.post.call_count == 2

    mock_aiohttp_session.post.assert_has_calls(
        [
            call(
                LOGIN_URL,
                data={
                    "token": "",
                    "email": "test@home-assistant.io",
                    "password": "Passw0rd",
                },
                headers=ANY,
            ),
            call(
                LOGIN_URL,
                data={
                    "token": "",
                    "loginRefreshToken": "12.34 56.78",
                    "email": "test@home-assistant.io",
                    "password": "Passw0rd",
                },
                headers=ANY,
            ),
        ]
    )


async def test_login_is_preserved(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html
    )

    client = make_client()

    await client.async_get_account_number()
    await client.async_get_account_number()

    assert mock_aiohttp_session.post.call_count == 1


async def test_login_failure(hass: HomeAssistant, mock_aiohttp_session, fixture_loader):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_error_html
    )

    client = make_client()

    with pytest.raises(AuthenticationError):
        await client.async_get_account_number()


async def test_login_requires_2fa_when_portal_redirects_to_verify(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    """Austin sends the email code and lands the login on /welcome/verify."""
    mock_aiohttp_session.post.return_value.url = URL(VERIFY_URL)
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_2fa_required_html
    )

    client = make_client()

    with pytest.raises(Requires2FAError):
        await client.async_get_account_number()


async def test_login_page_mentioning_verification_code_is_not_2fa(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    """Only the redirect to /welcome/verify means 2FA, not words on the page."""
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html.replace(
            "</body>", "<p>verification code two-factor</p></body>"
        )
    )

    client = make_client()

    assert await client.async_get_account_number() == "1234567-8900"


async def test_requires_2fa_is_not_retried_with_a_second_login(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    """Each login at the verify page emails a new code, so never post it twice."""
    mock_aiohttp_session.post.return_value.url = URL(VERIFY_URL)
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_2fa_required_html
    )

    client = make_client()

    with pytest.raises(Requires2FAError):
        await client.async_get_account_number()

    assert mock_aiohttp_session.post.call_count == 1


async def test_async_verify_2fa_posts_the_code(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html
    )

    client = make_client()

    await client.async_verify_2fa("123456")

    mock_aiohttp_session.post.assert_called_once_with(
        VERIFY_URL,
        data={"verificationCode": "123456"},
        headers=ANY,
    )


async def test_async_verify_2fa_rejects_an_expired_code(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    mock_aiohttp_session.post.return_value.url = URL(VERIFY_URL)
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.verify_code_expired_html
    )

    client = make_client()

    with pytest.raises(AuthenticationError) as exc:
        await client.async_verify_2fa("000000")

    assert "Your code has expired. A new code has been sent." in exc.value._errors


async def test_async_verify_2fa_rejects_when_still_on_the_verify_page(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    """Still on /welcome/verify without a message still means the code failed."""
    mock_aiohttp_session.post.return_value.url = URL(VERIFY_URL)
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_2fa_required_html
    )

    client = make_client()

    with pytest.raises(AuthenticationError):
        await client.async_verify_2fa("000000")


async def test_structure_change_failure(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_structure_change_failure_html
    )

    client = make_client()

    with pytest.raises(ScrapeError):
        await client.async_get_account_number()


async def test_async_get_account_number(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html
    )

    client = make_client()
    account_number = await client.async_get_account_number()

    assert account_number == "1234567-8900"


async def test_account_number_unmatchable(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.account_number_unmatchable_html
    )

    client = make_client()

    with pytest.raises(InvalidAccountNumberError):
        await client.async_get_account_number()


async def test_async_get_async_get_hourly_data(
    hass: HomeAssistant,
    mock_aiohttp_session,
    fixture_loader,
):
    mock_aiohttp_session.post.return_value.text.return_value = (
        fixture_loader.login_success_html
    )
    mock_aiohttp_session.get.return_value.text.return_value = (
        fixture_loader.realtime_api_response_json
    )

    client = make_client()
    hourly = await client.async_get_hourly_data()

    mock_aiohttp_session.get.assert_called_once_with(
        f"{PORTAL}/index.php/rest/v1/Chart/RealTimeChart",
        headers=ANY,
    )

    assert mock_aiohttp_session.post.call_count == 1  # for login
    assert hourly == [
        {
            "read_datetime": 1718823600,
            "gallons": 7.48,
            "flags": None,
            "leak_gallons": 0,
        },
        {"read_datetime": 1718827200, "gallons": 0, "flags": None, "leak_gallons": 0},
        {
            "read_datetime": 1718830800,
            "gallons": 7.48,
            "flags": None,
            "leak_gallons": 0,
        },
        {"read_datetime": 1718834400, "gallons": 0, "flags": None, "leak_gallons": 0},
    ]


async def test_2fa_demanded_after_the_refresh_token_step(
    hass: HomeAssistant, mock_aiohttp_session, fixture_loader
):
    """The code can also be asked for on the second login post."""
    resp1 = AsyncMock()
    resp1.url = URL(f"{PORTAL}/index.php/welcome/login")
    resp1.text.return_value = fixture_loader.login_refreshtoken_html
    resp2 = AsyncMock()
    resp2.url = URL(VERIFY_URL)
    resp2.text.return_value = fixture_loader.login_2fa_required_html
    mock_aiohttp_session.post.side_effect = [resp1, resp2]

    client = make_client()

    with pytest.raises(Requires2FAError):
        await client.async_get_account_number()
