from datetime import datetime,date,timedelta,timezone
from zoneinfo import ZoneInfo
import unittest,tempfile
from pv01_local.collector import collect,collect_with_retry,append_snapshot,selected,compare,rollup,bounds,reserve_attempt,failure_category,dashboard_days
from urllib.error import HTTPError,URLError
from pathlib import Path
UTC=timezone.utc;ZONE=ZoneInfo('Europe/Copenhagen'); DAY=date(2026,12,22)
S,E=bounds(DAY,ZONE); NOW=S-timedelta(hours=3); RUN=NOW-timedelta(hours=4)
CFG={'latitude':0,'longitude':0,'model':'test_model','groups':{'a':{'kwp':2,'factor':.8,'tilt':30,'compass_degrees':90},'b':{'kwp':1,'factor':1,'tilt':20,'compass_degrees':270}}}
def fetch(url,params):
    assert params['timezone']=='GMT'
    assert params['azimuth'] in (-90,90)
    assert 'start_date' not in params and 'end_date' not in params
    return {'utc_offset_seconds':0,'hourly_units':{'global_tilted_irradiance':'W/m²'},'hourly':{'time':[(S+timedelta(hours=i)).replace(tzinfo=None).isoformat() for i in range(25)],'global_tilted_irradiance':[100]*25}}
class Tests(unittest.TestCase):
    def record(self):return collect(CFG,DAY,ZONE,RUN,fetch,lambda:NOW)
    def test_collection_original_and_schema(self):
        r=self.record();self.assertEqual(len(r['slots']),24);self.assertAlmostEqual(r['total_kwh'],6.24);self.assertEqual(r['captured_at'],NOW.isoformat());self.assertNotIn('latitude',r)
    def test_incomplete(self):
        def bad(u,p):
            d=fetch(u,p);d['hourly']['global_tilted_irradiance'][3]=None;return d
        with self.assertRaises(ValueError):collect(CFG,DAY,ZONE,RUN,bad,lambda:NOW)
    def test_retry_temporary_failure_and_reuse_successful_group(self):
        calls={'a':0,'b':0};delays=[]
        def sometimes(url,params):
            key='a' if params['tilt']==30 else 'b';calls[key]+=1
            if key=='b' and calls[key]==1:raise URLError(TimeoutError('private'))
            return fetch(url,params)
        r=collect_with_retry(CFG,DAY,ZONE,RUN,sometimes,lambda:NOW,sleep=delays.append)
        self.assertEqual(len(r['slots']),24)
        self.assertEqual(calls,{'a':1,'b':2})
        self.assertEqual(delays,[30])
    def test_retry_exponential_backoff_is_bounded(self):
        calls=[];delays=[]
        def always_times_out(url,params):
            calls.append(params['tilt']);raise TimeoutError('private')
        with self.assertRaises(TimeoutError):
            collect_with_retry(CFG,DAY,ZONE,RUN,always_times_out,lambda:NOW,sleep=delays.append)
        self.assertEqual(delays,[30,60])
        self.assertEqual(len(calls),3)
    def test_non_transient_provider_error_is_not_retried(self):
        calls=[];delays=[]
        def bad_request(url,params):
            calls.append(params['tilt']);raise HTTPError('https://example.test/private',400,'private',{},None)
        with self.assertRaises(HTTPError):
            collect_with_retry(CFG,DAY,ZONE,RUN,bad_request,lambda:NOW,sleep=delays.append)
        self.assertEqual(len(calls),1);self.assertEqual(delays,[])
    def test_after_cutoff_never_backfill(self):
        with self.assertRaises(ValueError):collect(CFG,DAY,ZONE,RUN,fetch,lambda:S)
        r=self.record(); r['captured_at']=S.isoformat();self.assertIsNone(selected([r],DAY,ZONE))
    def test_immutable(self):
        r=self.record()
        with tempfile.TemporaryDirectory() as d:
            p=append_snapshot(d,r);before=p.read_bytes()
            with self.assertRaises(FileExistsError):append_snapshot(d,r)
            self.assertEqual(p.read_bytes(),before)
    def test_comparison_and_zeros(self):
        r=self.record()
        sol={'captured_at':NOW.isoformat(),'slots':[{'start':(S+timedelta(minutes=30*i)).isoformat(),'kw':.3} for i in range(48)]}
        pv={'slots':[{'start':(S+timedelta(minutes=30*i)).isoformat(),'kw':0.0} for i in range(48)]}
        result=compare(DAY,ZONE,{'forecast':sol,'production':pv},r,{S+timedelta(minutes=30*i) for i in range(48)})
        self.assertTrue(result['complete']);self.assertEqual(result['actual_dc_kwh_matched'],0)
        self.assertIsNone(rollup([result])['metrics']['solcast']['bias_pct'])
        pv['slots'][2]['kw']=None
        result=compare(DAY,ZONE,{'forecast':sol,'production':pv},r,{S+timedelta(minutes=30*i) for i in range(48)})
        self.assertEqual(result['matched_hours'],23);self.assertFalse(result['complete']);self.assertIsNone(rollup([result]))
    def test_dst(self):
        for d,length in [(date(2026,3,29),23),(date(2026,10,25),25)]:
            s,e=bounds(d,ZONE);self.assertEqual((e-s).total_seconds()/3600,length)
    def test_invalid_config(self):
        with self.assertRaises(ValueError):collect({**CFG,'latitude':None},DAY,ZONE,RUN,fetch,lambda:NOW)
    def test_full_single_run_horizon_with_trailing_nulls(self):
        def full(url,params):
            self.assertNotIn('start_date',params)
            self.assertNotIn('end_date',params)
            # Run starts before target; real API can return 168 rows, including
            # trailing unavailable forecast hours outside the target day.
            times=[RUN+timedelta(hours=i) for i in range(168)]
            vals=[100 if S<t<=E else None for t in times]
            return {'utc_offset_seconds':0,'hourly_units':{'global_tilted_irradiance':'W/m²'},
                    'hourly':{'time':[t.replace(tzinfo=None).isoformat() for t in times],'global_tilted_irradiance':vals}}
        r=collect(CFG,DAY,ZONE,RUN,full,lambda:NOW)
        self.assertEqual(len(r['slots']),24)
        self.assertAlmostEqual(r['total_kwh'],6.24)
    def test_oversized_horizon_rejected(self):
        def oversize(u,p):
            d=fetch(u,p)
            d['hourly']['time']*=17
            d['hourly']['global_tilted_irradiance']*=17
            return d
        with self.assertRaises(ValueError):collect(CFG,DAY,ZONE,RUN,oversize,lambda:NOW)
    def test_persistent_attempt_reservation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'attempts'
            self.assertTrue(reserve_attempt(p,DAY))
            self.assertFalse(reserve_attempt(p,DAY))
            self.assertTrue(reserve_attempt(p,DAY+timedelta(days=1)))
    def test_dashboard_archives_exact_date_and_status_after_midnight(self):
        r=self.record()
        with tempfile.TemporaryDirectory() as d:
            append_snapshot(d,r)
            next_day_start,_=bounds(DAY+timedelta(days=1),ZONE)
            view=dashboard_days(d,next_day_start+timedelta(hours=1),ZONE)
            self.assertIn(DAY.isoformat(),view['days'])
            self.assertEqual(view['forecast_status_by_date'][DAY.isoformat()]['status'],'valid')
            self.assertEqual(view['forecast_status_by_date'][(DAY+timedelta(days=1)).isoformat()]['status'],'missing')
    def test_dashboard_marks_invalid_target_snapshot_stale_and_hides_it(self):
        target=DAY+timedelta(days=1);start,end=bounds(target,ZONE)
        record={'schema':1,'kind':'open_meteo_forecast','target_date':target.isoformat(),
                'captured_at':start.isoformat(),'model_initialization_utc':(start-timedelta(hours=1)).isoformat(),
                'model':'test_model','total_kwh':2,'slots':[]}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/(target.isoformat()+'_invalid.json');path.write_text(__import__('json').dumps(record))
            view=dashboard_days(d,start+timedelta(hours=1),ZONE)
            self.assertNotIn(target.isoformat(),view['days'])
            self.assertEqual(view['forecast_status_by_date'][target.isoformat()]['status'],'stale')
    def test_sanitized_errors(self):
        self.assertEqual(failure_category(HTTPError('https://example.test/private',400,'private',{},None)),'provider_http_400')
        self.assertEqual(failure_category(URLError('private')),'provider_network')
        self.assertEqual(failure_category(ValueError('private')),'invalid_or_incomplete_forecast')
