import unittest
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from pv01_local.quality import valid_halves,candidates
IDS=('sensor.example_a','sensor.example_b')
S=datetime(2026,1,1,10,tzinfo=timezone.utc)
def row(a,b,v):return {'start':(S+timedelta(minutes=a)).isoformat(),'end':(S+timedelta(minutes=b)).isoformat(),'state':v}
class Quality(unittest.TestCase):
 def test_internal_gap(self):
  h={'history':{IDS[0]:[row(0,30,'5'),row(30,40,'6'),row(40,42,'unavailable'),row(42,60,'7')],IDS[1]:[row(0,60,'5')]}}
  self.assertEqual(valid_halves(h,S,S+timedelta(hours=1),IDS),{S})
  self.assertEqual(valid_halves({**h,'truncated':True},S,S+timedelta(hours=1),IDS),set())
 def test_uncovered_period(self):
  h={'history':{IDS[0]:[row(0,20,'5'),row(21,60,'6')],IDS[1]:[row(0,60,'5')]}}
  self.assertEqual(valid_halves(h,S,S+timedelta(hours=1),IDS),{S+timedelta(minutes=30)})
 def test_counter_reset(self):
  h={'history':{IDS[0]:[row(0,15,'5'),row(15,60,'3')],IDS[1]:[row(0,60,'5')]}}
  self.assertEqual(valid_halves(h,S,S+timedelta(hours=1),IDS),{S+timedelta(minutes=30)})
 def test_candidate(self):
  r=[{'rows':[{'start':(S+timedelta(days=i)).isoformat(),'open_meteo_kwh':2,'actual_dc_kwh':1}]} for i in range(21)]
  z=ZoneInfo('Europe/Copenhagen')
  self.assertEqual(candidates(r[:20],z),{})
  c=next(iter(candidates(r,z).values()))
  self.assertEqual(c['factor_candidate'],.5);self.assertTrue(c['improves_holdout']);self.assertFalse(c['applied'])
