"""Conservative gap mask and candidate-only historical correction."""
from datetime import datetime,timedelta
from math import isfinite
from statistics import median

HALF=timedelta(minutes=30)


def valid_halves(response,start,end,ids):
    if not isinstance(response,dict) or response.get('truncated',False) is not False:
        return set()
    history=response.get('history',{})
    common={start+i*HALF for i in range((end-start)//HALF)}
    for entity in ids:
        segments=[]
        try:
            for row in history[entity]:
                a,b=(datetime.fromisoformat(row[k]) for k in ('start','end'))
                if a.tzinfo is None or b.tzinfo is None or b<a: return set()
                try:
                    v=float(row['state'])
                    if not isfinite(v) or v<0:v=None
                except (ValueError,TypeError):v=None
                segments.append((a,b,v))
        except (KeyError,ValueError,TypeError):return set()
        segments.sort()
        valid=set()
        for t in common:
            finish=t+HALF;cursor=t;last=None;ok=True
            for a,b,v in segments:
                if b<=t or a>=finish:continue
                if a>cursor or v is None or (last is not None and v<last):
                    ok=False;break
                last=v;cursor=max(cursor,min(b,finish))
            if ok and cursor==finish:valid.add(t)
        common &= valid
    return common

def candidates(records,zone):
    """Fit median DC/raw ratio by season and local hour; held-out dates.
    Minimum 14 distinct train and 7 holdout dates per bin, >=.05 kWh raw.
    Never applies any factor automatically or attributes it to a panel group.
    """
    bins={}
    for record in records:
        if not record:continue
        for row in record.get('rows',[]):
            t=datetime.fromisoformat(row['start']).astimezone(zone)
            f,a=row['open_meteo_kwh'],row['actual_dc_kwh']
            if f<.05 or a<0:continue
            key=f'{(t.month%12)//3}:{t.hour:02}'
            bins.setdefault(key,{}).setdefault(t.date().isoformat(),[]).append((f,a))
    result={}
    for key,byday in bins.items():
        days=sorted(byday)
        if len(days)<21:continue
        train=[p for d in days[:-7] for p in byday[d]];test=[p for d in days[-7:] for p in byday[d]]
        factor=median(a/f for f,a in train)
        raw=sum(abs(a-f) for f,a in test)/len(test)
        corrected=sum(abs(a-f*factor) for f,a in test)/len(test)
        result[key]={'factor_candidate':factor,'train_days':len(days)-7,'holdout_days':7,'raw_mae':raw,'candidate_mae':corrected,'improves_holdout':corrected<raw,'applied':False}
    return result
