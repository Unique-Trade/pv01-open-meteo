import unittest
from datetime import datetime,timedelta,timezone
from pv01_local.model import *

class Tests(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2026,12,20,20,tzinfo=timezone.utc)
        self.e=self.t+timedelta(hours=1)
        self.c={"a":{"kwp":4,"factor":0.8},"b":{"kwp":3,"factor":0.9}}
    def test_azimuth(self):
        self.assertEqual([open_meteo_azimuth(x) for x in (0,90,180,270)],[-180,-90,0,90])
    def test_energy(self):
        self.assertAlmostEqual(interval_energy_kw_h(500,4,.8),1.6)
    def test_full(self):
        r=forecast({"a":{self.e:500},"b":{self.e:500}},self.c,self.t,self.t)
        self.assertAlmostEqual(comparable_total(r["intervals"],self.t,self.e),2.95)
        self.assertEqual(r["intervals"][0]["start_utc"],self.t.isoformat())
    def test_missing(self):
        r=forecast({"a":{self.e:500},"b":{}},self.c,self.t,self.t)
        self.assertIsNone(comparable_total(r["intervals"],self.t,self.e))
    def test_wrong_issued(self):
        with self.assertRaises(ValueError):
            forecast({"a":{},"b":{}},self.c,self.e,self.t)
    def test_missing_hour(self):
        self.assertIsNone(comparable_total([],self.t,self.e))
    def test_duplicate(self):
        r=forecast({"a":{self.e:500},"b":{self.e:500}},self.c,self.t,self.t)
        with self.assertRaises(ValueError):
            comparable_total(r["intervals"]*2,self.t,self.e)
if __name__ == "__main__":
    unittest.main()
