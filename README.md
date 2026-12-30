# Watts Home for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Tests](https://github.com/jimternet/ha-watts-home/actions/workflows/tests.yml/badge.svg)](https://github.com/jimternet/ha-watts-home/actions/workflows/tests.yml)
[![Validate](https://github.com/jimternet/ha-watts-home/actions/workflows/validate.yml/badge.svg)](https://github.com/jimternet/ha-watts-home/actions/workflows/validate.yml)

Unofficial Home Assistant integration for thermostats and controls managed by the **Watts Home** app:
SunStat, tekmar and Watts floor-heating thermostats, setpoint controls and snowmelt controllers.

> **Unofficial.** Not affiliated with or endorsed by Watts Water Technologies. It uses the same cloud API
> the Watts Home app uses. That API isn't published or supported for third parties, so it can change without notice.

## Features

- **Climate** entity per thermostat: off / heat / cool / heat-cool (whichever your device offers), an
  emergency-heat preset where available, setpoints, fan mode, current temperature and humidity, and whether
  it's heating, cooling or idle.
- Setpoint changes behave like the app: with the device schedule **on**, a change is a temporary hold.
  With the schedule **off**, it becomes the new setpoint.
- **Sensors** for each connected probe (room, floor, outdoor, slab, water) and humidity.
- **Snowmelt controls**: state, wet/dry snow sensor, manual melt switch, and the control's settings: melt, idle,
  storm, warm weather and cold weather temperatures, run times and sensor sensitivity.
- **Diagnostics** download with the raw device data (sign-in tokens and your address are removed).
- Polls the Watts cloud every 120 seconds by default. No local or Bluetooth control: the devices only talk to the cloud.

### Devices

| Device | Status |
|---|---|
| SunStat Core Plus | Tested on real hardware (reading, setpoint, mode) |
| SunStat / SunStat Gen IV / SunStat Baseboard | Should work (same data format as Core Plus); untested |
| tekmar 561 / 562 / 563 / 564 thermostats | Should work; untested |
| tekmar Setpoint Control 170 | Climate + water temperature; untested |
| tekmar Snowmelt 670 / 671 | 671 tested on real hardware (SunTouch ProMelt Smart Controller): readings, manual melt and all settings. 670 untested |

If you have one of the untested devices, open an issue with a **diagnostics download** attached
(Settings → Devices & services → Watts Home → ⋮ → Download diagnostics).

## Install with HACS

1. HACS → ⋮ (top right) → **Custom repositories**.
2. Repository: `https://github.com/jimternet/ha-watts-home`, Type: **Integration** → **Add**.
3. Search HACS for **Watts Home** → **Download**, then restart Home Assistant.
4. Settings → Devices & services → **Add integration** → **Watts Home**.

Manual install: copy `custom_components/watts_home` into your HA `config/custom_components/` folder and restart.

## Signing in

Watts' sign-in only sends you back to an app-style address (`msal4b3a6465-…://auth?code=…`),
which Home Assistant can't receive automatically. So setup has one copy-and-paste step:

1. Click **Sign in to Watts** in the setup dialog and log in with your Watts Home account.
2. The browser then tries to open an address starting with `msal4b3a6465-94dd-47c2-976c-18bc29c53c2f://auth`
   and shows an error, or nothing at all. That's expected.
3. Copy that address and paste it into the setup dialog:
   - **Chrome / Edge:** open DevTools (F12 / ⌥⌘I) → **Console** *before* you sign in. Copy the
     `Failed to launch 'msal…'` line. Pasting the whole line is fine.
   - **Safari / Firefox:** copy it from the address bar or the error page.

The code expires within a few minutes and works once. If it fails, the dialog gives you a fresh link.
After that, Home Assistant keeps you signed in and asks you to sign in again only if Watts revokes the session.

## API load

The integration tries to look like one more phone running the Watts app, not a scraper:

- **One poll** is one `GET /Location` plus one `GET /Location/{id}/Devices` per home. All devices in a
  home come back in that one call. With one home that's about **1,450 requests a day** at the default 120 s,
  plus a token refresh roughly every 15 minutes.
- **Interval:** 120 s by default, the same as the app's home screen. Change it under
  Settings → Devices & services → Watts Home → **Configure** (60–600 s).
- **After a change** made from Home Assistant, it polls every 30 s for 5 minutes, like the app does with a device
  screen open, then returns to the normal interval. Failures still back off.
- **Changes** (temperature, mode, fan) send one `PATCH` and then refresh once. Home Assistant spaces
  those refreshes at least 10 s apart.
- **Backoff:** when Watts is down or slow, the interval doubles after each failure up to 15 minutes.
  If Watts sends `Retry-After`, the integration waits that long (up to an hour). It goes back to normal after the first success.
- **Sign-in revoked:** polling stops until you sign in again.
- **Identifies itself** with `User-Agent: ha-watts-home/<version>`.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/pytest tests                     # offline suite: API library + HA integration
.venv/bin/ruff check custom_components tests tests_live scripts
```

See [TESTING.md](TESTING.md) for the full test plan, including the opt-in live tests against a real account:

```bash
.venv/bin/python scripts/watts_cli.py login        # once; stores a token in ~/.config/watts_home/
WATTS_LIVE=1 .venv/bin/pytest -p no:homeassistant tests_live -v
```

`scripts/watts_cli.py` is a command-line client on the same code: `list`, `dump` (raw JSON),
`mode`, `temp`, `resume`.

### Layout

```
custom_components/watts_home/
  api/            async Watts Home client with no Home Assistant imports (can become its own PyPI package)
  config_flow.py  sign-in UI      coordinator.py  polling
  climate.py      sensor.py       diagnostics.py
scripts/          watts_cli.py
tests/            offline tests (pytest-homeassistant-custom-component)
tests_live/       opt-in tests against the real cloud
```

## Known gaps

- Location home/away (the client supports it; no entity yet), schedule editing,
  demand-response opt-out, energy usage sensors.
- Brand icon not yet submitted to `home-assistant/brands`.

## License

MIT
