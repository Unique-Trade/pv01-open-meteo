# PV-01 Open-Meteo

A standalone, read-only Home Assistant pilot for collecting fixed-run day-ahead solar irradiance forecasts for independent physical PV groups. This does not control inverters, batteries, or energy schedules. No location or installation data is provided in this repository.

## Setup

Install as a custom integration from Marketplace, restart once, and add PV-01 Open-Meteo from Devices & Services. Configuration is local. Explicitly approve sending the HA location to Open-Meteo; this integration does not include coordinates in generated records or source code. Enter a JSON group map, e.g. `{"example":{"kwp":2,"tilt":20,"compass_degrees":180}}`. Supply two site-specific cumulative DC energy sensor IDs and an existing energy-archive JSON-lines filename in /media (schema: pre-day Solcast forecast slots, measured cumulative DC boundaries; see solar_history.py). If there is no compatible archive, comparison remains unavailable. Choose a Single Runs model with a 12 UTC cycle available by 21:00 local time. No fees or API credentials are managed; check Open-Meteo terms and model coverage before enabling.

## Operation

At 21:00 local time, collect the next day's complete UTC hourly tilted irradiance for each group from the Open-Meteo Single Runs API, and preserve the original snapshot locally. The `pv01_local.collect` action permits a one-time initial run after the selected model issue and before local midnight. Temporary HTTP 408/425/429/5xx and network/timeout failures receive at most two retries, after 30 and 60 seconds; the delay is capped at 120 seconds. Successful group responses are reused when a later group fails, so a retry does not repeat completed group lookups. Invalid or incomplete forecast data is not retried or replaced with synthetic values. Raw DC reference = kWp × GTI/1000, uncalibrated STC; no assumed local shade/temperature/system factors. Group totals are archived independently by target date. The daily sensor reports `forecast_status` and `forecast_status_today` as `valid`, `missing` or `stale`, and keeps a separate last-valid snapshot record. A failed refresh never substitutes an older target date for the current one. At 07:00, compare previous-day original forecasts on common full hours, excluding all known Recorder gaps and invalid counter states. Candidate seasonal/local-hour correction factors require independent holdout validation and are not automatically applied. Dashboard sensor `sensor.pv01_open_meteo` exposes exact-date original snapshots after date transition. Local data path: `/config/pv01_local_data`.

## Testing
Python standard-library unit tests: `python tests/run_tests.py`. HA runtime and live provider contract must be validated on the target installation. 

### 0.1.2

Temporary provider/network failures receive bounded exponential backoff. Successful per-group responses are cached for the retry cycle, forecast archives remain immutable, and exact-date status attributes distinguish `valid`, `missing` and `stale` records. Failure logs include the target date and an allowlisted error category only.

### 0.1.1
The Single Runs endpoint rejects calendar-date filters and returns the full model-run horizon. Request the run without `start_date` or `end_date`, bound the response size, then select only the exact target day's complete preceding-hour intervals locally. Failed attempts are reserved persistently for that target date; restarting Home Assistant does not retry them. Error logs contain only allowlisted categories/status codes, never a request URL, provider error body or coordinates. HTTP redirects are not followed.
