"""PV-01 independent comparison prototype. No Home Assistant or Modbus I/O.
Input irradiance is average W/m² for the preceding hour, timestamped UTC.
An explicit performance factor is required; no assumed site calibration.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite

UTC = timezone.utc

def open_meteo_azimuth(compass_degrees):
    """Compass north=0, east=90, south=180, west=270 -> OM south=0."""
    if not isfinite(compass_degrees) or not 0 <= compass_degrees < 360:
        raise ValueError("invalid compass azimuth")
    return compass_degrees - 180

def interval_energy_kw_h(irradiance, kwp, factor):
    if irradiance is None:
        return None
    if not all(isfinite(x) for x in (irradiance, kwp, factor)) or irradiance < 0 or kwp <= 0 or not 0 < factor <= 1:
        raise ValueError("invalid input")
    return irradiance * kwp * factor / 1000

def forecast(group_series, group_config, issued_at, received_at):
    """Return intersection-free hourly rows; unavailable groups yield null total."""
    if not group_config or set(group_series) != set(group_config):
        raise ValueError("all group configurations required")
    if issued_at.tzinfo is None or received_at.tzinfo is None or issued_at > received_at:
        raise ValueError("invalid issue/receipt time")
    end_times = sorted(set().union(*(set(s) for s in group_series.values())))
    result = []
    for end in end_times:
        if end.tzinfo is None or end.utcoffset() != timedelta(0) or end.minute or end.second or end.microsecond:
            raise ValueError("expected UTC whole-hour end timestamps")
        per = {g: interval_energy_kw_h(group_series[g].get(end), cfg["kwp"], cfg["factor"]) for g,cfg in group_config.items()}
        result.append({"start_utc":(end-timedelta(hours=1)).isoformat(),
                       "end_utc":end.isoformat(),"groups_kwh":per,
                       "total_kwh":sum(per.values()) if None not in per.values() else None})
    return {"source":"Open-Meteo","model_initialization_utc":issued_at.astimezone(UTC).isoformat(),
            "retrieved_utc":received_at.astimezone(UTC).isoformat(),"intervals":result}

def comparable_total(intervals, start_utc, end_utc):
    """Do not synthesize missing intervals or prorate non-hour-aligned boundaries."""
    if end_utc<=start_utc or (end_utc-start_utc)%timedelta(hours=1):
        raise ValueError("invalid horizon")
    expected = {(start_utc+timedelta(hours=i)).isoformat() for i in range(1,int((end_utc-start_utc)/timedelta(hours=1))+1)}
    by_end = {}
    for row in intervals:
        end = row["end_utc"]
        if end in expected:
            if end in by_end:
                raise ValueError("duplicate interval")
            by_end[end] = row["total_kwh"]
    if set(by_end) != expected or None in by_end.values():
        return None
    return sum(by_end.values())
