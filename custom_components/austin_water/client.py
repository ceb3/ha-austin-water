"""WaterSmart client to connect & scrape data."""

from __future__ import annotations

from collections.abc import Callable
import datetime as dt
import functools
import re
from typing import Any, TypedDict, cast

import aiohttp
from bs4 import BeautifulSoup, PageElement
from yarl import URL

from .const import AUTH_SESSION_COOKIE, PORTAL_HOST

PORTAL_URL = f"https://{PORTAL_HOST}"
LOGIN_URL = f"{PORTAL_URL}/index.php/welcome/login?forceEmail=1"
VERIFY_PATH = "/index.php/welcome/verify"
VERIFY_URL = f"{PORTAL_URL}{VERIFY_PATH}"

# Account number format is whatever the portal shows, so
# match on a string of non-whitespace characters.
ACCOUNT_NUMBER_RE = re.compile(r"^\S+$")

# Some WaterSmart portals (and the WAFs/CDNs in front of them) reject or serve
# different content to non-browser HTTP clients. Home Assistant's shared aiohttp
# session sends a non-browser User-Agent, which causes the login POST to fail
# authentication even with valid credentials. Send browser-like headers on the
# requests this client makes so the authenticated flow looks like a browser.
_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def _authenticated[F: Callable[..., Any], ReturnT](func: F) -> F:
    @functools.wraps(func)
    async def _pre_authenticate(
        self: WaterSmartClient,
        *args,  # noqa: ANN002
        **kwargs,  # noqa: ANN003
    ) -> ReturnT:
        await self._authenticate_if_needed()
        return cast("ReturnT", await func(self, *args, **kwargs))

    return cast("F", _pre_authenticate)


class AuthenticationError(Exception):
    """Authentication Error."""

    def __init__(self, errors: list[str] | None = None) -> None:
        """Initialize."""
        self._errors = errors


class InvalidAccountNumberError(Exception):
    """Invalid account number Error."""


class ScrapeError(Exception):
    """Scrape Error."""


class Requires2FAError(Exception):
    """Error to indicate 2FA code is required.

    Austin has already emailed a code by the time this is raised. The client does
    not log in again after it, because each login at the verify page emails
    another code.
    """


class UsageHistoryPayload(TypedDict):
    """UsageHistoryPayload class."""

    data: UsageHistory


class UsageHistory(TypedDict):
    """UsageHistory class."""

    series: list[UsageRecord]


class UsageRecord(TypedDict):
    """UsageRecord class."""

    read_datetime: int
    gallons: float | None
    leak_gallons: int | None
    flags: None


class WaterSmartClient:
    """WaterSmart Client."""

    def __init__(
        self,
        username: str,
        password: str,
        session: aiohttp.ClientSession = None,
        auth_session: str | None = None,
    ) -> None:
        """Initialize.

        ``auth_session`` is the cookie the portal sets once a 2FA code has been
        accepted. Sending it with a login lets the login skip 2FA.
        """
        self._username = username
        self._password = password
        self._session = session or aiohttp.ClientSession()
        self._account_number: str | None = None
        self._authenticated_at: dt.datetime | None = None

        if auth_session:
            self._session.cookie_jar.update_cookies(
                {AUTH_SESSION_COOKIE: auth_session}, response_url=URL(PORTAL_URL)
            )

    @property
    def auth_session(self) -> str | None:
        """The portal's long-lived login cookie, if there is one.

        Home Assistant's shared session holds cookies for many sites, so only the
        Austin portal's own cookie is ever read.
        """
        for cookie in self._session.cookie_jar:
            if cookie.key == AUTH_SESSION_COOKIE and cookie["domain"] == PORTAL_HOST:
                return cookie.value
        return None

    @_authenticated
    async def async_get_account_number(self) -> str | None:
        """Authenticate the client.

        Returns:
            The account number.
        """

        return self._account_number

    @_authenticated
    async def async_get_hourly_data(self) -> list[UsageRecord]:
        """Get hourly water usage data.

        Returns:
            The objects in the response data.
        """

        session = self._session
        response = await session.get(
            f"{PORTAL_URL}/index.php/rest/v1/Chart/RealTimeChart",
            headers=_DEFAULT_HEADERS,
        )
        response_json: UsageHistoryPayload = await response.json()

        return response_json["data"]["series"]

    async def _authenticate_if_needed(self) -> None:
        if not self._authenticated_at or self._authenticated_at < dt.datetime.now(
            tz=dt.UTC
        ) - dt.timedelta(minutes=10):
            await self._authenticate()
        self._authenticated_at = dt.datetime.now(tz=dt.UTC)

    async def _authenticate(self) -> None:
        session = self._session
        login_response = await session.post(
            LOGIN_URL,
            data={
                "token": "",
                "email": self._username,
                "password": self._password,
            },
            headers=_DEFAULT_HEADERS,
        )
        if _is_verify_page(login_response):
            raise Requires2FAError

        login_response_text = await login_response.text()
        soup = BeautifulSoup(login_response_text, "html.parser")

        login_refresh_token_node = soup.find("input", {"name": "loginRefreshToken"})
        login_refresh_token = (
            login_refresh_token_node.get("value", "")
            if login_refresh_token_node
            else None
        )

        if login_refresh_token:
            login_response = await session.post(
                LOGIN_URL,
                data={
                    "token": "",
                    "loginRefreshToken": login_refresh_token,
                    "email": self._username,
                    "password": self._password,
                },
                headers=_DEFAULT_HEADERS,
            )
            if _is_verify_page(login_response):
                raise Requires2FAError

            login_response_text = await login_response.text()
            soup = BeautifulSoup(login_response_text, "html.parser")

        errors = [error.text.strip() for error in soup.select(".error-message")]
        errors = [error for error in errors if error]

        if len(errors):
            raise AuthenticationError(errors)

        account = _assert_node(
            soup.find(id="account-navigation"), "Missing #account-navigation"
        )
        account_number_title = _assert_node(
            account.find(lambda node: node.get_text(strip=True) == "Account Number"),
            "Missing tag with string content `Account Number` under #account-navigation",
        )
        account_section = account_number_title.parent
        account_number_title.extract()

        account_number = account_section.text.strip()

        if not ACCOUNT_NUMBER_RE.match(account_number):
            self._account_number = None
            raise InvalidAccountNumberError("invalid account number: " + account_number)

        self._account_number = account_number

    async def async_verify_2fa(self, code: str) -> None:
        """Submit the emailed 2FA code.

        On success the portal sets ``auth_session``; read it from
        :attr:`auth_session`.

        Raises:
            AuthenticationError: If the portal does not accept the code.
        """
        verify_response = await self._session.post(
            VERIFY_URL,
            data={"verificationCode": code},
            headers=_DEFAULT_HEADERS,
        )

        soup = BeautifulSoup(await verify_response.text(), "html.parser")
        errors = [err.text.strip() for err in soup.select(".error-message")]
        errors = [err for err in errors if err]

        if errors:
            raise AuthenticationError(errors)

        if _is_verify_page(verify_response):
            raise AuthenticationError(["The verification code was not accepted"])


def _is_verify_page(response: aiohttp.ClientResponse) -> bool:
    """Tell whether the portal landed a request on its 2FA verify page.

    Returns:
        True when the response is the verify page.
    """
    return response.url.path == VERIFY_PATH


def _assert_node(node: PageElement, message: str) -> PageElement:
    if not node:
        raise ScrapeError(message)
    return node
