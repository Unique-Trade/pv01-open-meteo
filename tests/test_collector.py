from datetime import datetime,date,timedelta,timezone
from zoneinfo import ZoneInfo
import unittest,tempfile
from pv01_local.collector import collect,append_snapshot,selected,compare,rollup,bounds
UTC=timezone.utc;ZONE=ZoneInfo('Europe/Copenhagen'); DAY=date(2026,12,22)
S,E=bounds(DAY,ZONE); NOW=S-timedelta(hours=3); RUN=NOW-timedelta(hours=4)
CFG={'latitude':0,'longitude':0,'model':'test_model','groups':{'a':{'kwp':2,'factor':.8,'tilt':30,'compass_degrees':90},'b':{'kwp':1,'factor':1,'tilt':20,'compass_degrees':270}}}
def fetch(url,params):
    assert params['timezone']=='GMT'
    assert params['azimuth'] in (-90,90)
    return {'utc_offset_seconds':0,'hourly_units':{'global_tilted_irradiance':'W/m²'},'hourly':{'time':[(S+timedelta(hours=i)).replace(tzinfo=None).isoformat() for i in range(25)],'global_tilted_irradiance':[100]*25}}
class Tests(unittest.TestCase):
    def record(self):return collect(CFG,DAY,ZONE,RUN,fetch,lambda:NOW)
    def test_collection_original_and_schema(self):
        r=self.record();self.assertEqual(len(r['slots']),24);self.assertAlmostEqual(r['total_kwh'],6.24);self.assertEqual(r['captured_at'],NOW.isoformat());self.assertNotIn('latitude',r)
    def test_incomplete(self):
        def bad(u,p):
            d=fetch(u,p);d['hourly']['global_tilted_irradiance'][3]=None;return d
        with self.assertRaises(ValueError):collect(CFG,DAY,ZONE,RUN,bad,lambda:NOW)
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
