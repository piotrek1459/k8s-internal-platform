"""Owned cold-storage fixtures. No metrics or log products run in the sandbox."""
import json
from pathlib import Path
import uuid

import maintenance as m
import monitoring as profile


def uid():
    return str(uuid.uuid4())


def add_profile(plan):
    receipt = {'schemaVersion': 1, 'installationID': plan['identity']['installationID'],
               'namespaceUID': uid(), 'resources': {},
               'deployments': {name: {'uid': uid(), 'sha256': 'a' * 64} for name in profile.WRITERS},
               'volumes': {name: {'uid': uid(), 'pvUID': uid()} for name in profile.CLAIMS}}
    m.atomic(m.STATE / profile.RECEIPT, json.dumps(receipt).encode())
    plan['monitoring'] = receipt
    writers, stores = profile.entries(receipt, m.STORAGE)
    plan['deployments'].extend(writers)
    plan['volumes'].extend(stores)
    for store in stores:
        root = Path(store['path'])
        root.mkdir()
        (root / 'segment').write_text('before backup ' + store['name'])


def change_stores(plan):
    for store in plan['volumes']:
        if store['namespace'] == profile.NAMESPACE:
            (Path(store['path']) / 'segment').write_text('later data')


def verify_stores(plan):
    assert profile.read(m.STATE, plan['identity']) == plan['monitoring']
    profile.validate_plan(plan, m.STORAGE)
    for store in plan['volumes']:
        if store['namespace'] == profile.NAMESPACE:
            assert (Path(store['path']) / 'segment').read_text() == 'before backup ' + store['name']
