"""Validate user-local config without accessing actual HA location."""
import json,re
from .collector import validate_config

def parse_setup(data):
    if data.get('approve_ha_location') is not True:
        raise ValueError('consent')
    groups=json.loads(data['groups_json'])
    if not isinstance(groups,dict):raise ValueError('groups')
    # Uncalibrated STC: never silently apply assumed site-specific losses.
    groups={k:{'kwp':g['kwp'],'tilt':g['tilt'],'compass_degrees':g['compass_degrees'],'factor':1.0} for k,g in groups.items()}
    model=data['model']
    validate_config({'latitude':0,'longitude':0,'model':model,'groups':groups})
    ids=[i.strip() for i in data['counter_entities'].split(',')]
    if len(ids)!=2 or len(set(ids))!=2 or any(not re.fullmatch(r'sensor\.[a-z0-9_]+',i) for i in ids):raise ValueError('counters')
    archive=data['archive_filename']
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,60}\.(?:yaml|jsonl)',archive):raise ValueError('archive')
    return {'approve_ha_location':True,'groups':groups,'model':model,'counter_entities':ids,'archive_filename':archive}

