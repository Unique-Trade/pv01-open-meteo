"""PV-01 one-shot collector/comparator candidate; no HA/Modbus calls.
Only call after explicit private location, panel and provider configuration.
Network and clock are injected for deterministic testing.
"""
from datetime import datetime, timedelta, time, timezone
from math import isfinite
from pathlib import Path
from urllib.error import HTTPError, URLError
import json, os, re
from .model import forecast, open_meteo_azimuth
UTC=timezone.utc
URL='https://single-runs-api.open-meteo.com/v1/forecast'
MAX_HOURLY_SLOTS=400
MAX_ATTEMPTS=3
RETRY_BASE_SECONDS=30
RETRY_MAX_SECONDS=120

def failure_category(error):
    """Allowlisted diagnostics only; never log URLs, coordinates or response bodies."""
    if isinstance(error,HTTPError):
        return f'provider_http_{int(error.code)}'
    if isinstance(error,TimeoutError):return 'provider_timeout'
    if isinstance(error,URLError):
        return 'provider_timeout' if isinstance(error.reason,TimeoutError) else 'provider_network'
    if isinstance(error,json.JSONDecodeError):return 'invalid_json'
    if isinstance(error,ValueError):return 'invalid_or_incomplete_forecast'
    if isinstance(error,OSError):return 'local_storage_error'
    return 'unexpected_error'

def temporary_provider_failure(error):
    """Only retry bounded, plausibly transient transport/provider failures."""
    if isinstance(error,HTTPError):
        return int(error.code) in (408,425,429,500,502,503,504)
    return isinstance(error,(TimeoutError,ConnectionError,URLError))

def collect_with_retry(config,day,zone,run,fetch,clock,sleep=None,max_attempts=MAX_ATTEMPTS,
                       base_delay=RETRY_BASE_SECONDS,max_delay=RETRY_MAX_SECONDS,on_retry=None):
    """Retry only transient failures, caching successful per-group responses.

    Three attempts maximum, with 30s then 60s exponential delay (capped at 120s).
    Already successful group requests are reused on a later pass, avoiding duplicate
    provider calls when a later group times out.
    """
    import time as _time
    sleep=sleep or _time.sleep
    if isinstance(max_attempts,bool) or not isinstance(max_attempts,int) or max_attempts<1 or max_attempts>3:
        raise ValueError('max_attempts must be between 1 and 3')
    cache={}
    def cached_fetch(url,params):
        key=(url,tuple(sorted(params.items())))
        if key not in cache:cache[key]=fetch(url,params)
        return cache[key]
    for attempt in range(max_attempts):
        try:
            return collect(config,day,zone,run,cached_fetch,clock)
        except Exception as error:
            if attempt+1>=max_attempts or not temporary_provider_failure(error):raise
            delay=min(base_delay*(2**attempt),max_delay)
            if on_retry:on_retry(attempt+1,error,delay)
            sleep(delay)
    raise RuntimeError('unreachable retry state')

def reserve_attempt(directory, day):
    """Reserve this target day before I/O, including across HA restarts."""
    directory=Path(directory)
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    path=directory/(day.isoformat()+'.attempted')
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd,'w') as f:
        f.write('attempted\n')
        f.flush()
        os.fsync(f.fileno())
    return True

def bounds(day, zone):
    return datetime.combine(day,time(),zone).astimezone(UTC),datetime.combine(day+timedelta(days=1),time(),zone).astimezone(UTC)

def validate_config(config):
    for k,lo,hi in [('latitude',-90,90),('longitude',-180,180)]:
        v=config.get(k)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v) or not lo<=v<=hi: raise ValueError('missing or invalid location')
    if not re.fullmatch(r'[a-z0-9_]{2,40}',config.get('model','')): raise ValueError('explicit model required')
    groups=config.get('groups')
    if not isinstance(groups,dict) or not groups or len(groups)>16: raise ValueError('explicit groups required')
    for key,g in groups.items():
        if not isinstance(key,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,32}',key): raise ValueError('invalid group id')
        for k,lo,hi in [('kwp',0,100),('factor',0,1),('tilt',0,90),('compass_degrees',0,360)]:
            v=g.get(k)
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v) or not lo<=v<=hi or (k in ('kwp','factor') and v==0) or (k=='compass_degrees' and v==360): raise ValueError('missing/invalid panel parameters')
    return groups

def collect(config, day, zone, run, fetch, clock):
    """Fixed-run calls sequentially per group; no retry or fallback after cutoff.
    fetch(url, params) -> decoded JSON; clock() -> aware UTC receipt time."""
    groups=validate_config(config)
    start,end=bounds(day,zone); now=clock()
    if now.tzinfo is None or run.tzinfo is None or not run<=now<start: raise ValueError('run/procurement after cutoff or invalid timestamp')
    run=run.astimezone(UTC)
    if run.minute or run.second or run.microsecond: raise ValueError('run must be whole UTC hour')
    times={}; receipts={}
    for key,g in groups.items():
        params={'latitude':config['latitude'],'longitude':config['longitude'],'models':config['model'],
                'run':run.strftime('%Y-%m-%dT%H:%M'),'timezone':'GMT','hourly':'global_tilted_irradiance',
                'tilt':g['tilt'],'azimuth':open_meteo_azimuth(g['compass_degrees'])}
        data=fetch(URL,params); received=clock()
        if not now<=received<start: raise ValueError('forecast received after cutoff')
        hourly=data.get('hourly',{}); ts=hourly.get('time',[]); vs=hourly.get('global_tilted_irradiance',[])
        if data.get('utc_offset_seconds')!=0 or data.get('hourly_units',{}).get('global_tilted_irradiance')!='W/m²' or len(ts)!=len(vs) or len(ts)>MAX_HOURLY_SLOTS: raise ValueError('invalid Open-Meteo contract')
        vals={}
        for t,v in zip(ts,vs):
            dt=datetime.fromisoformat(t); dt=dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
            if start<dt<=end:
                if dt in vals: raise ValueError('duplicate interval')
                vals[dt]=v
        times[key]=vals; receipts[key]=received.isoformat()
    result=forecast(times,groups,run,max(datetime.fromisoformat(v) for v in receipts.values()))
    slots=[]
    for row in result['intervals']:
        if row['total_kwh'] is not None: slots.append({'start':row['start_utc'],'end':row['end_utc'],'kw':row['total_kwh'],'groups_kwh':row['groups_kwh']})
    expected={(start+i*timedelta(hours=1)).isoformat() for i in range(int((end-start).total_seconds()/3600))}
    if {s['start'] for s in slots}!=expected: raise ValueError('incomplete forecast; no substitution')
    return {'schema':1,'kind':'open_meteo_forecast','target_date':day.isoformat(),'captured_at':result['retrieved_utc'],
            'model_initialization_utc':result['model_initialization_utc'],'model':config['model'],
            'group_receipts':receipts,'baseline':'uncalibrated_stc','group_totals_kwh':{g:sum(x['groups_kwh'][g] for x in slots) for g in groups},'slots':slots,'total_kwh':sum(s['kw'] for s in slots)}

def append_snapshot(directory, record):
    """Immutable atomic publication; same day/run already stored is never overwritten."""
    directory=Path(directory); directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    name=record['target_date']+'_'+re.sub('[^0-9]','',record['model_initialization_utc'])+'.json'
    path=directory/name
    # Exclusive publication using a same-directory temporary file + hardlink.
    import tempfile
    fd,temp=tempfile.mkstemp(prefix='.pending-',dir=directory)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(record,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.link(temp,path)
    finally:
        os.unlink(temp)
    return path

def selected(records,day,zone):
    start,end=bounds(day,zone)
    valid=[]
    for r in records:
        try:
            captured=datetime.fromisoformat(r['captured_at']);issued=datetime.fromisoformat(r['model_initialization_utc'])
            if r.get('target_date')!=day.isoformat() or not issued<=captured<start: continue
            rows=r['slots']; times=[(datetime.fromisoformat(x['start']),datetime.fromisoformat(x['end'])) for x in rows]
            expected=[(start+i*timedelta(hours=1),start+(i+1)*timedelta(hours=1)) for i in range(int((end-start).total_seconds()/3600))]
            if sorted(times)!=expected or any(not isinstance(x['kw'],(int,float)) or isinstance(x['kw'],bool) or not isfinite(x['kw']) or x['kw']<0 for x in rows): continue
            valid.append(r)
        except (ValueError,TypeError,KeyError): continue
    return max(valid,key=lambda r:datetime.fromisoformat(r['captured_at']),default=None)

def compare(day,zone,solar_archive,open_meteo,valid_half_hours):
    """Matched full UTC hours only (same sample set for both providers).
    Actual missing half-hours are not interpolated. Totals and MAE are kWh."""
    start,end=bounds(day,zone)
    sol=solar_archive.get('forecast') or {}; actual=solar_archive.get('production') or {}
    try:
        if datetime.fromisoformat(sol['captured_at'])>=start: return None
    except (KeyError,ValueError,TypeError): return None
    om=selected([open_meteo] if open_meteo else [],day,zone)
    if not om: return None
    def index(rows):
        result={}
        for r in rows:
            try: t=datetime.fromisoformat(r['start']);v=r['kw']
            except (TypeError,ValueError,KeyError): continue
            if t in result: raise ValueError('duplicate')
            result[t]=v if isinstance(v,(int,float)) and not isinstance(v,bool) and isfinite(v) and v>=0 else None
        return result
    try: s,a,o=index(sol.get('slots',[])),index(actual.get('slots',[])),index(om['slots'])
    except ValueError: return None
    rows=[]
    for i in range(int((end-start).total_seconds()/3600)):
        t=start+i*timedelta(hours=1); t2=t+timedelta(minutes=30)
        v=[s.get(t),s.get(t2),a.get(t),a.get(t2),o.get(t)]
        if t in valid_half_hours and t2 in valid_half_hours and None not in v: rows.append(((v[0]+v[1])/2,v[4],(v[2]+v[3])/2,t.isoformat()))
    if not rows:return None
    metrics={}
    for i,k in enumerate(('solcast','open_meteo')):
        err=[r[i]-r[2] for r in rows]
        metrics[k]={'forecast_kwh':sum(r[i] for r in rows),'mae_hourly_kwh':sum(abs(e) for e in err)/len(err),'bias_kwh':sum(err)}
    return {'target_date':day.isoformat(),'matched_hours':len(rows),'expected_hours':int((end-start).total_seconds()/3600),
            'actual_dc_kwh_matched':sum(r[2] for r in rows),'metrics':metrics,'complete':len(rows)==(end-start).total_seconds()/3600,
            'rows':[{'start':r[3],'solcast_kwh':r[0],'open_meteo_kwh':r[1],'actual_dc_kwh':r[2]} for r in rows],
            'provenance':{'solcast_capture':sol['captured_at'],'open_meteo_capture':om['captured_at'],'model_run':om['model_initialization_utc']}}

def rollup(days):
    """7/30 day reporting only for complete comparable days; no invented metrics."""
    rows=[d for d in days if d and d.get('complete')]
    if not rows:return None
    hours=sum(d['matched_hours'] for d in rows); actual=sum(d['actual_dc_kwh_matched'] for d in rows)
    return {'days':len(rows),'hours':hours,'actual_dc_kwh':actual,'metrics':{k:{
        'mae_hourly_kwh':sum(d['metrics'][k]['mae_hourly_kwh']*d['matched_hours'] for d in rows)/hours,
        'bias_kwh':sum(d['metrics'][k]['bias_kwh'] for d in rows),
        'bias_pct':sum(d['metrics'][k]['bias_kwh'] for d in rows)/actual*100 if actual>0 else None} for k in ('solcast','open_meteo')}}

def dashboard_days(directory,now,zone):
    """Only original complete snapshots; matches optional solar card entity attribute."""
    day=now.astimezone(zone).date(); days={}
    statuses={}
    for offset in (-1,0,1):
        target=day+timedelta(days=offset)
        files=list(Path(directory).glob(target.isoformat()+'_*.json'))
        records=[]
        for p in files:
            try:
                if p.stat().st_size<=128*1024:
                    r=json.loads(p.read_text())
                    if datetime.fromisoformat(r['captured_at'])<=now:records.append(r)
            except (OSError,ValueError,TypeError,KeyError):continue
        row=selected(records,target,zone)
        if row:days[target.isoformat()]={k:row[k] for k in ('captured_at','slots','model','model_initialization_utc','total_kwh')}
        latest=max((r.get('captured_at') for r in records if isinstance(r.get('captured_at'),str)),default=None)
        statuses[target.isoformat()]={'status':'valid' if row else ('stale' if files else 'missing'),
                                      'captured_at':row['captured_at'] if row else latest}
    latest_valid=max(({'target_date':k,**v,'total_kwh':days[k]['total_kwh']} for k,v in statuses.items()
                      if v['status']=='valid'),key=lambda r:r['captured_at'],default=None)
    return {'days':days,'forecast_status_by_date':statuses,'last_valid_forecast':latest_valid}
