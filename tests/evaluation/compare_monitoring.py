#!/usr/bin/env python3
"""Recompute the three paired M8 trials from host counters and HTTPS requests."""
import argparse
import gzip
import json
import math
from pathlib import Path
import re
import statistics

from common import canonical_hash
from load import summarize
from observability import PRODUCTS, summarize_window, validate_samples

PROFILES = ('lightweight', 'full')
SECONDS = {'idle': 30, 'loaded': 85}
RATE, WARMUP, STEADY = 20, 10, 60


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def rows(path):
    compressed = Path(str(path) + '.gz')
    require(path.is_file() != compressed.is_file(), 'expected exactly one raw or compressed trace')
    content = path.read_bytes() if path.is_file() else gzip.decompress(compressed.read_bytes())
    return [json.loads(line) for line in content.splitlines()]


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value) is not None


def window(folder, profile, condition):
    seconds = SECONDS[condition]
    records = rows(folder / (condition + '.jsonl'))
    kinds = ['attempt', 'before'] + ['sample'] * (seconds + 1) + ['after', 'summary']
    require([r['kind'] for r in records] == kinds, 'incomplete host trace')
    attempt, summary = records[0], records[-1]
    require(attempt['schemaVersion'] == 2 and attempt['verifiedProfile'] is True
            and attempt['declaredProfile'] == profile and attempt['condition'] == condition
            and attempt['seconds'] == seconds and attempt['intervalSeconds'] == 1, 'unexpected sampling plan')
    identity = {k: v for k, v in records[1].items() if k != 'kind'}
    require(records[-2] == dict(identity, kind='after'), 'inventory changed within window')
    for key in ('workloadFingerprint', 'baseInstanceFingerprint', 'instanceFingerprint', 'monitoringFingerprint'):
        require(fingerprint(identity[key]), 'invalid inventory fingerprint')
    full = profile == 'full'
    require(identity['runningContainers'] >= identity['applicationPods'] + identity['monitoringPods']
            and identity['monitoringPods'] == (len(PRODUCTS) if full else 0)
            and (identity['monitoringFingerprint'] != canonical_hash([])) == full
            and identity['applicationPods'] > 0, 'incorrect monitoring or application inventory')
    samples = records[2:-2]
    validate_samples(samples, seconds)
    require(summary == dict(kind='summary', complete=True, samples=len(samples), **summarize_window(samples)),
            'host summary differs from raw observations')
    return identity, samples


def client(folder):
    meta = json.loads((folder / 'summary.json').read_text())
    require('url' not in meta and 'addressOverride' not in meta
            and meta['certificateVerification'] is True and fingerprint(meta['targetFingerprint'])
            and meta['protocol'] == 'HTTP/1.1' and meta['maximumOutstandingRequests'] == 32
            and (meta['ratePerSecond'], meta['warmupSeconds'], meta['durationSeconds']) == (RATE, WARMUP, STEADY),
            'client configuration differs')
    start = meta['startedEpochSeconds']
    receipt = json.loads((folder / 'started.json').read_text())
    require(receipt == {'startedEpochSeconds': start, 'expectedRequestsIncludingWarmup': RATE * (WARMUP + STEADY),
                        'targetFingerprint': meta['targetFingerprint']}, 'client start receipt differs')
    require(math.isfinite(start) and start + WARMUP + STEADY - 1 / RATE <= meta['finishedEpochSeconds']
            <= start + WARMUP + STEADY + 5, 'incomplete request window')
    requests = rows(folder / 'requests.jsonl')
    count = RATE * (WARMUP + STEADY)
    require(len(requests) == count, 'missing or duplicated requests')
    servers = set()
    for seq, request in enumerate(sorted(requests, key=lambda r: r['sequence'])):
        require('applicationHostname' not in request, 'unredacted demo hostname')
        require(type(request['sequence']) is int and request['sequence'] == seq
                and request['warmup'] is (seq < RATE * WARMUP)
                and abs(request['scheduledEpochSeconds'] - (start + seq / RATE)) < 0.001,
                'invalid request schedule')
        delay = request['scheduleDelaySeconds']
        require(0 <= delay <= 2 and request.get('error') != 'client_saturated'
                and abs(request['startedEpochSeconds'] - request['scheduledEpochSeconds'] - delay) < 0.5
                and 0 <= request['latencyMilliseconds'] < math.inf
                and request['startedEpochSeconds'] + request['latencyMilliseconds'] / 1000
                <= meta['finishedEpochSeconds'] + 0.5, 'invalid client timing or saturation')
        require(type(request['success']) is bool, 'missing request outcome')
        if request['success']:
            require(request['status'] == 200 and request['applicationVersion'] == 'v1'
                    and fingerprint(request['applicationFingerprint']) and 'error' not in request,
                    'unexpected successful response')
            servers.add(request['applicationFingerprint'])
        else:
            require(bool(request.get('error')), 'missing failure reason')
    require(len(servers) == 1, 'could not identify a single stable demo server')
    result = summarize(requests, expected_count=RATE * STEADY, expected_total=count)
    require(result['complete'] and all(meta[k] == v for k, v in result.items()), 'client summary differs from trace')
    require(result['successful'] > 0, 'no successful steady requests for latency comparison')
    measured = {'requests': result['requests'], 'errors': result['requests'] - result['successful'],
                'warmupErrors': sum(1 for r in requests if r['warmup'] and not r['success']),
                'successfulRequestsPerSecond': result['successful'] / STEADY,
                'p95Milliseconds': result['latencyMilliseconds']['p95']}
    return start, (meta['targetFingerprint'], servers.pop()), measured


def trial(folder, profile):
    identity, idle = window(folder, profile, 'idle')
    next_identity, loaded = window(folder, profile, 'loaded')
    require(identity == next_identity, 'idle and loaded inventories differ')
    require(idle[-1]['epochSeconds'] < loaded[0]['epochSeconds'], 'overlapping host recordings')
    clock = json.loads((folder / 'clock.json').read_text())
    # The midpoint of a workstation SSH round trip bounds host clock uncertainty.
    sent, received, host = (clock[key] for key in ('sentEpochSeconds', 'receivedEpochSeconds', 'hostEpochSeconds'))
    require(0 < received - sent <= 0.5 and host <= idle[0]['epochSeconds']
            and loaded[0]['epochSeconds'] - host <= 180,
            'missing or stale clock comparison')
    offset = host - (sent + received) / 2
    require(abs(offset) <= 0.5, 'host and workstation clocks differ')
    start, target, request_stats = client(folder / 'client')
    delta = start + offset - loaded[0]['epochSeconds']
    require(0 <= delta <= 5, 'client did not start within the prescribed window')
    first = start + offset + WARMUP
    steady = [s for s in loaded if first <= s['epochSeconds'] <= first + STEADY]
    require(len(steady) >= STEADY - 1 and steady[-1]['epochSeconds'] - steady[0]['epochSeconds'] >= STEADY - 2,
            'insufficient steady-state coverage')
    capacities = {(s['memoryTotalBytes'], s['diskTotalBytes']) for s in (idle[0], loaded[0])}
    require(len(capacities) == 1, 'capacity changed')
    common = {k: identity[k] for k in ('release', 'machine', 'kernel', 'logicalCPUs', 'baseInstanceFingerprint',
                                       'workloadFingerprint', 'applicationPods')}
    common.update(baseContainers=identity['runningContainers'] - identity['monitoringPods'],
                  capacities=list(capacities.pop()), target=list(target))
    return common, {'profile': profile, 'start': idle[0]['epochSeconds'], 'end': loaded[-1]['epochSeconds'],
                    'monitoringFingerprint': identity['monitoringFingerprint'], 'steadySamples': len(steady),
                    'clockOffsetSeconds': round(offset, 6), 'clockUncertaintySeconds': round((received - sent) / 2, 6),
                    'idle': summarize_window(idle), 'loaded': {**summarize_window(steady), **request_stats}}


def compare(root):
    pairs, differences = [], {}
    reference = products = previous_first = None
    last_end = 0
    for number in range(1, 4):
        measurements = {}
        for profile in PROFILES:
            common, result = trial(Path(root) / f'pair-{number}' / profile, profile)
            if reference is None:
                reference = common
            require(reference == common, 'release, host, baseline containers, workload or demo changed')
            if profile == 'full':
                if products is None:
                    products = result['monitoringFingerprint']
                require(products == result['monitoringFingerprint'], 'monitoring images or resources changed')
            measurements[profile] = result
        first, second = sorted(measurements.values(), key=lambda row: row['start'])
        require(last_end < first['start'] and first['end'] < second['start'], 'reused or overlapping trials')
        require(first['profile'] != previous_first, 'the first profile must alternate between pairs')
        previous_first, last_end = first['profile'], second['end']
        delta = {}
        for condition in SECONDS:
            core, full = (measurements[name][condition] for name in PROFILES)
            delta[condition] = {key: round(full[key] - core[key], 6) for key in core}
            for key, value in delta[condition].items():
                differences.setdefault(condition, {}).setdefault(key, []).append(value)
        pairs.append({'pair': number, 'first': previous_first, 'observations': measurements, 'fullMinusLightweight': delta})
    ranges = {condition: {key: {'min': min(values), 'median': statistics.median(values), 'max': max(values)}
                          for key, values in fields.items()} for condition, fields in differences.items()}
    return {'schemaVersion': 1, 'shared': reference, 'pairs': pairs, 'pairedDifferences': ranges}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    try:
        print(json.dumps(compare(parser.parse_args().directory), indent=2, allow_nan=False))
    except (OSError, EOFError, KeyError, TypeError, IndexError, ValueError) as error:
        parser.error(str(error))
