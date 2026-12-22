"""Separate opt-in integration; never calls Huawei, HSEM, Solcast or AI."""
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler
import asyncio,json,logging,time
from homeassistant.helpers.event import async_track_time_change
from .collector import collect_with_retry,append_snapshot,selected,compare,rollup,dashboard_days,bounds,URL,reserve_attempt,failure_category
from .quality import valid_halves,candidates
from .solar_history import read_history
UTC=timezone.utc
_LOG=logging.getLogger(__name__)
DOMAIN="pv01_local"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        # Location consent is for the fixed Open-Meteo endpoint only.
        return None

def fetch(url,params):
    if url!=URL:raise ValueError("unexpected URL")
    with build_opener(NoRedirect()).open(url+'?'+urlencode(params),timeout=30) as resp:
        raw=resp.read(1024*1024+1)
    if len(raw)>1024*1024:raise ValueError("oversized response")
    time.sleep(1)
    return json.loads(raw)

async def async_setup_entry(hass,entry):
    if entry.data.get('approve_ha_location') is not True: return False
    zone=ZoneInfo(hass.config.time_zone)
    private=Path(hass.config.path('pv01_local_data'))
    ids=tuple(entry.data['counter_entities'])
    archive=Path('/media')/entry.data['archive_filename']
    model=entry.data['model']
    groups=entry.data['groups']
    attempted=set()
    lock=asyncio.Lock()
    async def refresh():
        attrs=await hass.async_add_executor_job(dashboard_days,private/'forecasts',datetime.now(UTC),zone)
        local_day=datetime.now(UTC).astimezone(zone).date()
        today=local_day.isoformat()
        tomorrow=(local_day+timedelta(days=1)).isoformat()
        row=attrs['days'].get(tomorrow)
        statuses=attrs['forecast_status_by_date']
        attrs.update(friendly_name='PV-01 Open-Meteo (raw DC)',unit_of_measurement='kWh',baseline='uncalibrated_stc',
                     configured_group_count=len(groups),configured_kwp=sum(g['kwp'] for g in groups.values()),model=model,
                     forecast_target_date=tomorrow,forecast_status=statuses[tomorrow]['status'],
                     forecast_status_today=statuses[today]['status'])
        hass.states.async_set('sensor.pv01_open_meteo',row['total_kwh'] if row else 'unavailable',attrs)
    async def collect_job(_):
        async with lock:
            try:
                now=datetime.now(UTC); day=now.astimezone(zone).date()+timedelta(days=1)
                run=now.replace(hour=12,minute=0,second=0,microsecond=0)
                def job():
                    cfg={'model':model,'groups':groups,'latitude':hass.config.latitude,'longitude':hass.config.longitude}
                    if list((private/'forecasts').glob(day.isoformat()+'_*.json')):return
                    if not reserve_attempt(private/'attempts',day):return
                    def retry_log(attempt,error,delay):
                        _LOG.warning("PV-01 retry target_date=%s retry=%s/%s delay_seconds=%s category=%s",
                                     day.isoformat(),attempt,2,delay,failure_category(error))
                    append_snapshot(private/'forecasts',collect_with_retry(
                        cfg,day,zone,run,fetch,lambda:datetime.now(UTC),on_retry=retry_log))
                if day in attempted or now<run+timedelta(hours=5):return
                attempted.add(day)
                await hass.async_add_executor_job(job)
                await refresh()
            except Exception as error:
                _LOG.warning("PV-01 forecast collection failed target_date=%s category=%s; bounded retries exhausted or failure non-transient",
                             day.isoformat() if 'day' in locals() else 'unknown',failure_category(error))
                try:await refresh()
                except Exception:_LOG.warning("PV-01 status refresh unavailable after collection failure")
    async def compare_job(_):
        async with lock:
            try:
                now=datetime.now(UTC);day=now.astimezone(zone).date()-timedelta(days=1);start,end=bounds(day,zone)
                has_forecast=await hass.async_add_executor_job(lambda: any((private/'forecasts').glob(day.isoformat()+'_*.json')))
                if not has_forecast:return
                response=await hass.services.async_call('recorder','get_history',{'entity_id':list(ids),'start_time':start.isoformat(),'end_time':end.isoformat(),'allow_truncation':False},blocking=True,return_response=True)
                def job():
                    hist=read_history(now,zone,archive)['days'].get(day.isoformat(),{})
                    records=[json.loads(p.read_text()) for p in (private/'forecasts').glob(day.isoformat()+'_*.json')]
                    result=compare(day,zone,hist,selected(records,day,zone),valid_halves(response,start,end,ids))
                    if not result:return
                    directory=private/'comparisons';directory.mkdir(parents=True,exist_ok=True,mode=0o700)
                    path=directory/(day.isoformat()+'.json')
                    if not path.exists():
                        with path.open('x') as out:json.dump(result,out,allow_nan=False)
                    rows=[json.loads(p.read_text()) for p in sorted(directory.glob('????-??-??.json'))[-400:]]
                    report={'correction_candidates':candidates(rows,zone)}
                    for n in (7,30):report[str(n)]=rollup([r for r in rows if (day-timedelta(days=n-1)).isoformat()<=r['target_date']<=day.isoformat()])
                    temp=private/'report.tmp';temp.write_text(json.dumps(report,allow_nan=False));temp.replace(private/'report.json')
                await hass.async_add_executor_job(job)
                await refresh()
            except Exception:
                _LOG.warning("PV-01 comparison unavailable; missing data not filled")
    async def midnight(_):
        await refresh()
    entry.async_on_unload(async_track_time_change(hass,midnight,hour=0,minute=0,second=30))
    entry.async_on_unload(async_track_time_change(hass,collect_job,hour=21,minute=0,second=15))
    entry.async_on_unload(async_track_time_change(hass,compare_job,hour=7,minute=0,second=15))
    # One explicit on-demand collection, subject to the same issue/capture cutoff and duplicate guard.
    async def manual_collect(call):
        await collect_job(None)
    hass.services.async_register(DOMAIN,'collect',manual_collect)
    entry.async_on_unload(lambda: hass.services.async_remove(DOMAIN,'collect'))
    await refresh()
    return True

async def async_unload_entry(hass,entry):
    hass.states.async_remove('sensor.pv01_open_meteo')
    return True
