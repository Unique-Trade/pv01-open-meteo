import unittest,json
from pv01_local.setup_data import parse_setup
S={'approve_ha_location':True,'groups_json':json.dumps({'demo':{'kwp':2,'tilt':20,'compass_degrees':180}}),'model':'dwd_icon_eu','counter_entities':'sensor.example_a,sensor.example_b','archive_filename':'energy-archive.jsonl'}
class Setup(unittest.TestCase):
 def test_generic_group(self):
  row=parse_setup(S)
  self.assertEqual(row['groups']['demo']['factor'],1.0)
  self.assertNotIn('latitude',row)
  self.assertEqual(row['counter_entities'],['sensor.example_a','sensor.example_b'])
 def test_consent(self):
  with self.assertRaises(ValueError):parse_setup({**S,'approve_ha_location':False})
 def test_bad_path(self):
  with self.assertRaises(ValueError):parse_setup({**S,'archive_filename':'../private.yaml'})
 def test_duplicate_counters(self):
  with self.assertRaises(ValueError):parse_setup({**S,'counter_entities':'sensor.example_a,sensor.example_a'})
