"""Every step, error and abort the config flow can show needs text."""

import json
from pathlib import Path

import pytest

TRANSLATIONS = json.loads(
    Path(__file__)
    .parent.parent.joinpath("custom_components/austin_water/translations/en.json")
    .read_text()
)["config"]


@pytest.mark.parametrize(
    "step", ["user", "2fa", "reauth_confirm", "reauth_2fa"]
)
def test_step_has_title_description_and_labels(step):
    text = TRANSLATIONS["step"][step]
    assert text["title"]
    assert text["description"]
    assert text["data"]


@pytest.mark.parametrize(
    "error", ["cannot_connect", "invalid_auth", "invalid_code", "unknown"]
)
def test_error_has_text(error):
    assert TRANSLATIONS["error"][error]


@pytest.mark.parametrize("reason", ["already_configured", "reauth_successful"])
def test_abort_has_text(reason):
    assert TRANSLATIONS["abort"][reason]


def test_there_is_no_host_field_any_more():
    assert "host" not in TRANSLATIONS["step"]["user"]["data"]
