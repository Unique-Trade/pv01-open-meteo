# PV-01 Open-Meteo

A standalone, read-only Home Assistant pilot for collecting fixed-run day-ahead solar irradiance forecasts for independent physical PV groups. This does not control inverters, batteries, or energy schedules. No location or installation data is provided in this repository.

## Setup

Install as a custom integration from Marketplace, restart once, and add PV-01 Open-Meteo from Devices & Services. Configuration is local. Explicitly approve sending the HA location to Open-Meteo; this integration does not include coordinates in generated records or source code. Enter a JSON group map, e.g. `{"example":{"kwp":2,"tilt":20,"compass_degrees":180}}`. Supply two site-specific cumulative DC energy sensor IDs and an existing energy-archive JSON-lines filename in /media (schema: pre-day Solcast forecast slots, measured cumulative DC boundaries; see solar_history.py). If there is no compatible archive, comparison remains unavailable. Choose a Single Runs model with a 12 UTC cycle available by 21:00 local time. No fees or API credentials are managed; check Open-Meteo terms and model coverage before enabling.

## Operation

At 21:00 local time, collect the next day's complete UTC hourly tilted irradiance for each group from the Open-Meteo Single Runs API, and preserve the original snapshot locally. The `pv01_local.collect` action permits a one-time initial run after the selected model issue and before local midnight. No retries or synthetic replacement. Raw DC reference = kWp × GTI/1000, uncalibrated STC; no assumed local shade/temperature/system factors. Group totals are archived independently. At 07:00, compare previous-day original forecasts on common full hours, excluding all known Recorder gaps and invalid counter states. Candidate seasonal/local-hour correction factors require independent holdout validation and are not automatically applied. Dashboard sensor `sensor.pv01_open_meteo` exposes the available original snapshots. Local data path: `/config/pv01_local_data`. 

## Testing
Python standard-library unit tests: `python tests/run_tests.py`. HA runtime and live provider contract must be validated on the target installation. 

### 0.1.1
The Single Runs endpoint rejects calendar-date filters and returns the full model-run horizon. Request the run without `start_date` or `end_date`, bound the response size, then select only the exact target day's complete preceding-hour intervals locally. Failed attempts are reserved persistently for that target date; restarting Home Assistant does not retry them. Error logs contain only allowlisted categories/status codes, never a request URL, provider error body or coordinates. HTTP redirects are not followed.
