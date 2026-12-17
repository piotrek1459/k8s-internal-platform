#!/usr/bin/env python3
"""Sample the lightweight native Linux installation without modifying workloads."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time

from common import canonical_hash
from host import Host, memory_info

RELEASE = Path('/etc/k8s-internal-platform/release.json')
STORAGE = '/var/lib/rancher/k3s'


def identity(host):
    meta = json.loads(RELEASE.read_text())
    fields = {'version': r'\d+\.\d+\.\d+', 'commit': r'[a-f0-9]{40}', 'architecture': r'amd64|arm64',
              'k3s': r'v\d+\.\d+\.\d+\+k3s\d+', 'helm': r'v\d+\.\d+\.\d+'}
    if not all(isinstance(meta.get(k), str) and re.fullmatch(pattern, meta[k]) for k, pattern in fields.items()):
        raise ValueError('invalid release identity')
    machine = platform.machine()
    if meta['architecture'] != {'aarch64': 'arm64', 'x86_64': 'amd64'}.get(machine):
        raise ValueError('release architecture mismatch')
    # Compare container identities locally. Only aggregate fingerprints leave the host.
    instances, workloads = [], []
    for pod in host.kube('get', 'pods', '-A')['items']:
        status, metadata = pod['status'], pod['metadata']
        if status['phase'] == 'Succeeded':
            continue
        if (metadata.get('deletionTimestamp') or status['phase'] != 'Running'
                or not any(c['type'] == 'Ready' and c['status'] == 'True' for c in status.get('conditions', []))):
            raise ValueError('unstable pods')
        containers = status['containerStatuses']
        if not containers or any(not c['ready'] for c in containers):
            raise ValueError('unready containers')
        for c in containers:
            instances.append((metadata['uid'], c['containerID'], c['restartCount']))
        if metadata['namespace'] == 'platform-apps':
            workloads.append(canonical_hash([sorted(c['imageID'] for c in containers),
                                             [c.get('resources', {}) for c in pod['spec']['containers']]]))
    if not instances:
        raise ValueError('missing inventory')
    return {'release': {k: meta[k] for k in fields}, 'machine': machine, 'kernel': platform.release(),
            'logicalCPUs': os.cpu_count(), 'runningContainers': len(instances),
            'instanceFingerprint': canonical_hash(sorted(instances)),
            'applicationPods': len(workloads), 'workloadFingerprint': canonical_hash(sorted(workloads))}


def read_sample():
    # The first eight counters include guest time in user/nice already.
    columns = Path('/proc/stat').read_text().splitlines()[0].split()
    ticks = [int(value) for value in columns[1:9]]
    memory = memory_info()
    disk = shutil.disk_usage(STORAGE)
    if (columns[0] != 'cpu' or len(ticks) != 8 or min(ticks) < 0
            or not 0 <= memory['MemAvailable'] <= memory['MemTotal'] or memory['MemTotal'] <= 0):
        raise ValueError('invalid host counters')
    return {'cpuTicks': ticks, 'memoryTotalBytes': memory['MemTotal'],
            'memoryAvailableBytes': memory['MemAvailable'], 'diskTotalBytes': disk.total,
            'diskFreeBytes': disk.free, 'diskUsedBytes': disk.used}


def busy_percent(previous, current):
    delta = [b - a for a, b in zip(previous, current, strict=True)]
    total = sum(delta)
    # Linux iowait can decrease. Reject that interval rather than inventing CPU usage.
    if len(delta) != 8 or total <= 0 or min(delta) < 0:
        raise ValueError('invalid CPU interval')
    return round(100 * (total - delta[3] - delta[4]) / total, 4)


def sample(host, output, condition, seconds):
    """Emit JSON Lines incrementally so an interrupted run retains its observations."""
    def emit(kind, **values):
        print(json.dumps({'kind': kind, **values}), file=output, flush=True)

    if condition not in ('idle', 'loaded') or not 3 <= seconds <= 900:
        raise ValueError('expected idle or loaded and 3–900 seconds')
    emit('attempt', schemaVersion=1, declaredProfile='lightweight', condition=condition,
         startedUTC=datetime.now(timezone.utc).isoformat(), seconds=seconds, intervalSeconds=1)
    rows = []
    stage = 'initial-inventory'
    try:
        before = identity(host)
        emit('before', **before)
        stage = 'host-counters'
        start = time.monotonic()
        for index in range(seconds + 1):
            time.sleep(max(0, start + index - time.monotonic()))
            row = read_sample()
            row['elapsedSeconds'] = round(time.monotonic() - start, 6)
            row['epochSeconds'] = time.time()
            emit('sample', **row)
            rows.append(row)
        stage = 'final-inventory'
        after = identity(host)
        emit('after', **after)
        if before != after:
            raise ValueError('inventory changed')
        stage = 'interval-validation'
        # A suspended workstation or adjusted clock can make wall time jump
        # while monotonic sampling still looks regular. Reject such a window
        # before matching it to request timestamps from a separate client.
        first_offset = rows[0]['epochSeconds'] - rows[0]['elapsedSeconds']
        for index, row in enumerate(rows):
            offset = row['epochSeconds'] - row['elapsedSeconds']
            if abs(offset - first_offset) > 0.5 or abs(row['elapsedSeconds'] - index) > 0.5:
                raise ValueError('clock discontinuity or missed interval')
            if (row['diskTotalBytes'] != rows[0]['diskTotalBytes']
                    or row['memoryTotalBytes'] != rows[0]['memoryTotalBytes']):
                raise ValueError('capacity change')
            if index:
                busy_percent(rows[index - 1]['cpuTicks'], row['cpuTicks'])
    except (OSError, KeyError, TypeError, IndexError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        emit('summary', complete=False, samples=len(rows), failedStage=stage, errorType=type(error).__name__)
        return False

    emit('summary', complete=True, samples=len(rows),
         cpuBusyPercent=busy_percent(rows[0]['cpuTicks'], rows[-1]['cpuTicks']),
         medianUsedMemoryBytes=statistics.median(r['memoryTotalBytes'] - r['memoryAvailableBytes'] for r in rows),
         minimumFreeDiskBytes=min(r['diskFreeBytes'] for r in rows),
         diskUsedChangeBytes=rows[-1]['diskUsedBytes'] - rows[0]['diskUsedBytes'])
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--condition', choices=('idle', 'loaded'), required=True)
    parser.add_argument('--seconds', type=int, default=60)
    parser.add_argument('--output', type=Path, help='New private JSONL file. Default: standard output.')
    args = parser.parse_args()
    if platform.system() != 'Linux' or not 3 <= args.seconds <= 900:
        parser.error('Linux and 3–900 seconds required')
    if not args.output:
        return 0 if sample(Host(), sys.stdout, args.condition, args.seconds) else 1
    fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as stream:
        return 0 if sample(Host(), stream, args.condition, args.seconds) else 1


if __name__ == '__main__':
    raise SystemExit(main())
