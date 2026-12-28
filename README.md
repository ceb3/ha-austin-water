# Austin Water for Home Assistant

[![Build](https://img.shields.io/github/actions/workflow/status/ceb3/ha-austin-water/pytest.yml)](https://github.com/ceb3/ha-austin-water/actions)

Water usage from the City of Austin's **MyATXWater** portal
(`austintx.watersmart.com`, built on [WaterSmart by VertexOne][vertexone]) in Home
Assistant: two sensors, an hourly history for the Energy dashboard, and sign-in that
copes with the portal's email two-factor code.

This is a fork of [wbyoung/watersmart][upstream], narrowed to Austin. The portal
address is fixed in the code, and the two-factor sign-in is written and tested against
Austin's portal only. Other WaterSmart utilities may do two-factor differently, so use
the upstream integration for those.

_Unofficial: this project is not affiliated with, endorsed by, or sponsored by the City of
Austin or Austin Water. The Austin Water name and logo belong to the City of Austin and
are used here only to identify the service this integration connects to._

_Note: Austin posts usage with a delay, often 4 to 20 hours. The data in Home
Assistant is only as fresh as the portal's._

## Installation

### HACS

1. In Home Assistant, open HACS and search for **Austin Water**.
2. Download it and restart Home Assistant.

If the search does not find it, add it as a custom repository: open the menu at the
top right of HACS, choose **Custom repositories**, add
`https://github.com/ceb3/ha-austin-water` with the type **Integration**, and search
again.

### Manual

Copy `custom_components/austin_water` from this repository into your Home Assistant
`custom_components` folder and restart.

## Setup

[![Add the integration][config-flow-badge]][config-flow-start]

Or go to **Settings, Devices & services, Add integration, Austin Water**.

1. Enter the email and password you use for MyATXWater.
2. If your account has two-factor sign-in, Austin emails you a verification code.
   Enter it on the next screen.

The code is needed once. Austin then issues a long-lived sign-in (about six months)
that Home Assistant keeps and sends with every later login, so the hourly refresh
does not ask for a code or email you. When that sign-in expires Home Assistant shows
a **Repair**: choose it, submit the form (this is what makes Austin email a new code),
and enter the code. Nothing is emailed until you submit that form, and polling stops
while the repair is waiting, so a forgotten repair never sends a stream of emails.

If you changed your password, type the new one in that same form.

## Sensors

### `sensor.austin_water_most_recent_full_day_usage`

Gallons used on the most recent full day of data available.

Attributes: `related`, a list of `start` and `gallons` objects covering that day.

### `sensor.austin_water_most_recent_hour_usage`

Gallons used in the most recent hour of data available.

Attributes: `start`, the start of the hour, and `related`, a list of `start` and
`gallons` objects starting from that hour.

## Energy dashboard

The integration imports the hourly series into Home Assistant's long-term statistics,
so it can be the water source in the [Energy dashboard][energy-water]. Choose the
statistic named **Austin Water consumption**.

On first run it imports the entire history the portal exposes, which for Austin goes
back to December 2022. Later refreshes resume from an hour old enough to have
settled (about two days back, since the portal keeps revising recent hours) and
re-import everything after it. Its `statistic_id` comes from the config entry's
internal id (`austin_water:<entry_id>`), so changing your password or signing in
again keeps writing to the same series.

### Known limitations

- Corrections the portal makes more than about two days after the fact are not
  picked up. Removing and re-adding the integration triggers a fresh full import.
- The portal's API is undocumented and may change without notice.

## Services

### `austin_water.get_hourly_history`

Fetches hourly water usage. Find the `config_entry` value in **Developer tools,
Actions**, by choosing the action and switching to YAML.

* `config_entry`: **required** Config entry to use. Example: `1b4a46c6cba0677bbfb5a8c53e8618b0`.
* `cached`: Accept data from the integration cache instead of re-fetching. Defaults to `false`.
* `start`: Start time. Example: `2024-06-19T19:30:00-07:00`.
* `end`: End time. Example: `2024-06-19T21:30:00-07:00`.

## Privacy

Your email and password are stored in Home Assistant's config entry, as with any
integration that signs in for you. The long-lived `auth_session` sign-in is stored
there too. Diagnostics downloads redact the email, the password and `auth_session`.

## Credits

This integration is based on [wbyoung/watersmart][upstream] (Apache License 2.0),
including the statistics import. The two-factor sign-in started from
[PR 40][upstream-pr] by ColonelCobra14. The portal sign-in flow with the long-lived
`auth_session` cookie was first described in the Home Assistant community thread
[WaterSmart utility portal via MQTT][community-thread] by jmwick.

Icon designed by [bsd studio][bsd-attribution].

[vertexone]: https://www.vertexone.com/products/watersmart
[upstream]: https://github.com/wbyoung/watersmart
[upstream-pr]: https://github.com/wbyoung/watersmart/pull/40
[community-thread]: https://community.home-assistant.io/t/watersmart-utility-portal-home-assistant-via-mqtt-austin-water-others/1005474
[energy-water]: https://www.home-assistant.io/docs/energy/water/
[config-flow-start]: https://my.home-assistant.io/redirect/config_flow_start/?domain=austin_water
[config-flow-badge]: https://my.home-assistant.io/badges/config_flow_start.svg
[bsd-attribution]: https://thenounproject.com/creator/nesterenko.ruslan
