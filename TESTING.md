# Test plan

Three layers, from fast and offline to slow and real:

| Layer | Where | Network | Runs in CI | Command |
|---|---|---|---|---|
| 1. API library unit tests | `tests/test_api_*.py` | none (HTTP mocked) | yes | `pytest tests` |
| 2. Home Assistant integration tests | `tests/test_{config_flow,init,climate,sensor,diagnostics}.py` | none (client mocked) | yes | `pytest tests` |
| 3. Live tests against a real account | `tests_live/` | real Watts cloud | **no** (needs your login) | `WATTS_LIVE=1 pytest -p no:homeassistant tests_live` |
| 4. Manual acceptance in a real HA | checklist below | real | no | by hand after a HACS install |

Layers 1 and 2 must pass before every commit (CI runs them, plus `hassfest` and the HACS validator).
Layer 3 runs before a release. It changes the real device and restores it afterwards.

---

## Layer 1: API library (`custom_components/watts_home/api/`)

### Auth (`test_api_auth.py`)
| # | Case | Expectation |
|---|---|---|
| A1 | PKCE pair | challenge = base64url(SHA-256(verifier)), verifier 43–128 chars |
| A2 | Authorize URL | client ID, `msal…://auth` redirect, S256, scopes incl. `offline_access` + API scope |
| A3 | `extract_code` from bare redirect, Chrome "Failed to launch" console line, or bare code | code returned |
| A4 | `extract_code` with wrong state / `error=` / empty | `WattsHomeAuthError` |
| A5 | Code exchange success | `TokenSet` with expiry, refresh token, id token |
| A6 | Code exchange 400 (`invalid_grant`) | `WattsHomeAuthError` with B2C message |
| A7 | Token endpoint unreachable | `WattsHomeConnectionError` |
| A8 | `TokenManager` refreshes only when within 120 s of expiry | no call when fresh, one call when stale |
| A9 | Refresh keeps old refresh/id token if the response omits them; fires `on_update` | callback receives new set |
| A10 | `TokenSet` round-trips through `as_dict`; `subject` reads `oid`/`sub` from the id token | |
| A11 | Token endpoint returns 5xx or an HTML error page | connection error, refresh token kept (no forced sign-in) |
| A12 | Token endpoint returns 429 with `Retry-After` | rate-limit error carrying the delay |
| A13 | Token endpoint rejects with a non-JSON body | auth error; request carries our `User-Agent` |

### Client (`test_api_client.py`, HA's `AiohttpClientMocker`)
| # | Case | Expectation |
|---|---|---|
| C1 | Every request carries `Authorization: Bearer`, `Api-Version: 2.0` | headers present |
| C2 | Envelope `{errorNumber:0, body}` | body returned |
| C3 | Non-zero `errorNumber` | `WattsHomeApiError(error_number)` |
| C4 | HTTP 401 once | refresh, retry, success |
| C5 | HTTP 401 twice | `WattsHomeAuthError` |
| C6 | HTTP 4xx/5xx | `WattsHomeApiError(status)` |
| C7 | Connection error / timeout | `WattsHomeConnectionError` |
| C8 | Endpoints: locations, location devices, device, refresh | correct URL and verb |
| C9 | `set_mode`, `set_fan_mode`, `set_schedule_enabled`, `set_location_away` | exact PATCH body |
| C10 | `set_temperature`, schedule **on**: changed value → `HeatHold`/`CoolHold`; same value → no call | mirrors app |
| C11 | `set_temperature`, schedule **off** → `Heat`/`Cool` | mirrors app |
| C12 | `cancel_hold` per mode (Heat, Cool, Auto, Off) | null holds or no call |
| C13 | List bodies as bare array or `{items:[…]}` | both parsed |
| C14 | HTTP 429 with `Retry-After: 90` | `WattsHomeRateLimitError(retry_after=90)`, no retry inside the client |
| C15 | HTTP 503 with `Retry-After` | API error that keeps `retry_after` |
| C16 | `Retry-After` parsing | seconds, HTTP date, past date → 0, junk → none |

### Models (`test_api_models.py`)
| # | Case | Expectation |
|---|---|---|
| M1 | Real SunStat Core Plus fixture (redacted capture) | id, nested location id, Target.Min/Max range, idle op, sensors, energy, kWh |
| M2 | tekmar 563 (synthetic) | Schedule HeatMin/Max range, hours usage unit |
| M3 | Setpoint control 170 (synthetic) | `HeatMinLimit`/`HeatMaxLimit` range |
| M4 | Snowmelt 670 (synthetic) | `is_snowmelt`, not a thermostat |
| M5 | Offline: `isConnected:false` or `Schedule:null` | `is_offline` |
| M6 | Faulted/absent sensors (`Status` ≠ `Okay`) | excluded |
| M7 | Case-insensitive keys | parsed |
| M8 | `current_temperature` follows `Target.Sensor`, falls back to Room, then Floor | |
| M9 | Location away state as int or string | |

## Layer 2: Home Assistant integration (`pytest-homeassistant-custom-component`)

### Config flow (`test_config_flow.py`)
| # | Case | Expectation |
|---|---|---|
| F1 | Form shows a sign-in link placeholder | `auth_url` starts with `https://login.watts.io/` |
| F2 | Valid paste → entry created with token, unique ID = B2C `oid` | `CREATE_ENTRY` |
| F3 | Bad code / B2C error | `invalid_auth`, new link issued |
| F4 | Network failure | `cannot_connect` |
| F5 | Unexpected exception | `unknown` |
| F6 | Same account twice | abort `already_configured` |
| F7 | Reauth, same account | tokens replaced, `reauth_successful` |
| F8 | Reauth, different account | abort `unique_id_mismatch` |
| F9 | Rate limited during sign-in | form error `rate_limited` |
| O1 | Options: set update interval | stored in entry options |
| O2 | Options: interval outside 60–600 s | rejected |

### Setup and coordinator (`test_init.py`)
| # | Case | Expectation |
|---|---|---|
| I1 | Setup + unload | `LOADED` → `NOT_LOADED` |
| I2 | Auth failure on first poll | `SETUP_ERROR` + reauth flow started |
| I3 | API/connection failure on first poll | `SETUP_RETRY` |
| I4 | Token refresh during a poll | new tokens written to the config entry |
| I5 | Poll failure after setup | entities become unavailable, recover on next good poll |
| I6 | Device registry entry | manufacturer Watts, model name |
| I7 | Device offline (no data) when HA starts, then reconnects | its entities are added on the next good poll, once |

### Polling load and backoff (`test_init.py`)

| ID | Scenario | Expected |
|---|---|---|
| P1 | Default interval | 120 s (the app's home-screen rate); 1 locations call + 1 devices call per location per poll |
| P2 | Interval from options | used at setup |
| P3 | Options changed while running | applied without a reload or a new sign-in |
| P4 | Repeated failures | interval doubles 240 → 480 → 900 s cap; first success resets; ≤ 7 polls in a failing hour |
| P5 | Server sends `Retry-After` | honoured when longer than the backoff, capped at 1 h |
| P6 | Sign-in revoked | polling stops; one reauth flow |
| P7 | `api.const.VERSION` | matches `manifest.json` |
| P8 | Command sent | polls every 30 s for 5 minutes, then the normal interval |
| P9 | Command period during a backoff | backoff is not shortened |

### Climate (`test_climate.py`)
| # | Case | Expectation |
|---|---|---|
| CL1 | SunStat (Off/Heat only) state | `heat`, modes `[off, heat]`, target, current, min/max, step, `hvac_action: idle` |
| CL2 | tekmar Heat/Cool/Auto/Emer | modes incl. `heat_cool`, emergency-heat preset |
| CL3 | `set_temperature` | PATCH `{Heat: x}` (schedule off) or `{HeatHold: x}` (schedule on) |
| CL4 | `set_temperature` in heat_cool with low/high | heat + cool |
| CL5 | `set_hvac_mode` off / heat | PATCH `{Mode: "Off"}` / `{Mode: "Heat"}` |
| CL6 | Unsupported mode | `HomeAssistantError`, no call |
| CL7 | `turn_on` / `turn_off` | picks best available mode / Off |
| CL8 | Preset emergency heat | `{Mode: "Emer"}` |
| CL9 | API error on command | `HomeAssistantError` |
| CL10 | PATCH reply merges into state immediately | state updates before next poll |
| CL11 | Offline device | entity unavailable |
| CL12 | Snowmelt device | no climate entity |

### Snowmelt (`test_snowmelt.py`)
Redacted 671 capture: readings, settings, wet/dry, offline, commands and command errors.

### Sensors and diagnostics (`test_sensor.py`, `test_diagnostics.py`)
| # | Case | Expectation |
|---|---|---|
| S1 | One sensor per present probe + humidity | entity IDs and values, °F |
| S2 | Absent probe | no entity |
| D1 | Diagnostics | tokens, address, owner and user IDs redacted; device data present |

## Layer 3: live (`tests_live/`, opt-in)

Needs `~/.config/watts_home/token.json` (run `scripts/watts_cli.py login`). Every test that changes something
records the starting state and restores it in a `finally` block.

| # | Case | Default | Restores |
|---|---|---|---|
| L1 | Sign-in token refresh works | on | — |
| L2 | Locations and devices read, all parse | on | — |
| L3 | Every device in the fixture-free model list has sane values (range, unit, mode in options) | on | — |
| L4 | Setpoint +1° → device reports it within 30 s → restore | on | setpoint |
| L5 | Mode → Off → back to original | `WATTS_LIVE_MODE=1` | mode |
| L6 | Schedule on → setpoint change becomes a hold → resume → schedule restored | `WATTS_LIVE_SCHEDULE=1` | schedule, setpoint |
| L7 | Location away → home | `WATTS_LIVE_AWAY=1` | away state |

## Layer 4: manual acceptance in Home Assistant

1. HACS → ⋮ → Custom repositories → add `https://github.com/jimternet/ha-watts-home` (Integration) → Download → restart.
2. Add integration → Watts Home → sign in → paste. Expect the entry titled "Watts Home" and one device per thermostat.
3. Thermostat card: target and current temperatures match the Watts app; changing the target updates the app within a minute.
4. Off → Heat from HA; check the app.
5. Room/floor sensor history graphs fill in over an hour.
6. Download diagnostics: no tokens or address in the file.
7. Restart HA: entities come back without signing in again.
8. Settings → System → Logs: no `watts_home` errors over 24 h. The refresh token renews on its own.
9. HACS update path: bump version, tag a release, HACS offers the update.
