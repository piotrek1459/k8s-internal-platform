#!/usr/bin/env python3
"""Journaled, platform-only upgrade; recovery restores state, not just Helm."""
import argparse
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time

import maintenance as m

UPGRADE_TOOLS = Path('/usr/local/lib/k8s-internal-platform-upgrade')
PERMIT = Path('/run/k8s-internal-platform-upgrade.json')
PHASES = {'fencing', 'quiescing', 'snapshotting', 'awaiting-copy', 'applying',
          'verifying', 'recovering', 'recovery-verifying', 'committed', 'recovered', 'resuming', 'unfencing', 'complete'}
DECIDED = {'committed', 'recovered', 'resuming', 'unfencing', 'complete'}
MODULES = ('monitoring.py', 'monitoring_profile.py', 'monitoring_setup.py', 'maintenance.py', 'recovery.py', 'upgrade.py', 'upgrade_payload.py',
           'upgrade_transaction.py', 'upgrade_host.py', 'home.py', 'baselines.json')
WRAPPER = b'''#!/bin/sh
if [ "$1" = status ]; then
  exec /usr/bin/python3 /usr/local/lib/k8s-internal-platform-upgrade/upgrade_transaction.py "$@"
fi
exec /usr/bin/systemd-run --quiet --wait --collect --pipe \\
  --unit=platform-upgrade --service-type=exec \\
  --property=KillMode=control-group --property=Restart=no --property=TimeoutStopSec=15s \\
  --property=WorkingDirectory="$PWD" \\
  --setenv="SUDO_UID=${SUDO_UID:-0}" --setenv="SUDO_GID=${SUDO_GID:-0}" \\
  /usr/bin/python3 /usr/local/lib/k8s-internal-platform-upgrade/upgrade_transaction.py "$@"
'''


def validate_upgrade_journal(data):
    m.require(data['formatVersion'] == 1 and data['kind'] == 'upgrade'
              and data['phase'] in PHASES and isinstance(data['plan'], dict)
              and isinstance(data['id'], str) and re.fullmatch(r'[0-9a-f]{32}', data['id']),
              'invalid upgrade journal')
    if data['phase'] in DECIDED:
        m.require(data.get('outcome') in ('source', 'target'), 'upgrade decision is missing')
        m.require((data['phase'] != 'committed' or data['outcome'] == 'target')
                  and (data['phase'] != 'recovered' or data['outcome'] == 'source'), 'inconsistent upgrade decision')
    return data


def process_identity(pid):
    # Field 22 follows a comm value which may contain spaces and parentheses.
    raw = Path('/proc') / str(pid) / 'stat'
    fields = raw.read_text().rsplit(')', 1)[1].split()
    if fields[0] in ('Z', 'X', 'x'): raise ProcessLookupError('coordinator is not alive')
    return fields[19]


def permit(journal):
    value = {'id': journal.data['id'], 'boot': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
             'pid': os.getpid(), 'start': process_identity(os.getpid())}
    m.atomic(PERMIT, json.dumps(value).encode())


def boot_allowed(service, directory=m.WORK, owner=0):
    path = directory / 'journal.json'
    if not path.exists() and not path.is_symlink():
        return True
    info = path.lstat()
    m.require(stat.S_ISREG(info.st_mode) and info.st_uid == owner and not info.st_mode & 0o077,
              'unsafe startup journal')
    data = m.validate_journal(json.loads(path.read_text()))
    if data['kind'] != 'upgrade':
        return data['phase'] in ('resuming', 'complete')
    if data['phase'] in DECIDED:
        return True
    # Uncommitted application/ingress writers stay stopped. A live coordinator
    # may start K3s with all apps scaled to zero and the broker write-fenced.
    if service != 'k3s':
        return False
    try:
        info = PERMIT.lstat()
        m.require(stat.S_ISREG(info.st_mode) and info.st_uid == owner and not info.st_mode & 0o077,
                  'unsafe coordinator permit')
        value = json.loads(PERMIT.read_text())
        return (value['id'] == data['id'] and value['boot'] == Path('/proc/sys/kernel/random/boot_id').read_text().strip()
                and type(value['pid']) is int and value['pid'] > 1 and process_identity(value['pid']) == value['start'])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def install_tools(source):
    m.private_directory(UPGRADE_TOOLS)
    for name in MODULES:
        path = source / name
        m.require(path.is_file() and not path.is_symlink(), 'incomplete standalone upgrade helpers')
        m.atomic(UPGRADE_TOOLS / name, path.read_bytes(), 0o600)
    wrapper = WRAPPER
    path = Path('/usr/local/sbin/platform-upgrade')
    m.require(not path.is_symlink() and (not path.exists() or path.read_bytes() == wrapper), 'foreign upgrade command')
    m.atomic(path, wrapper, 0o755)
    for service in ('k3s', 'platform-network'):
        directory = Path('/etc/systemd/system') / (service + '.service.d')
        if service == 'platform-network' and not Path('/etc/systemd/system/platform-network.service').exists():
            continue
        directory.mkdir(mode=0o755, exist_ok=True)
        path = directory / '90-platform-maintenance.conf'
        legacy = '[Service]\nExecCondition=+/usr/bin/python3 /usr/local/lib/k8s-internal-platform/maintenance.py boot-check\n'
        current = '[Service]\nExecCondition=+/usr/bin/python3 ' + str(UPGRADE_TOOLS / 'upgrade_transaction.py') + ' boot-check --service ' + service + '\n'
        m.require(not path.is_symlink() and (not path.exists() or path.read_text() in (legacy, current)), 'foreign maintenance startup guard')
        m.atomic(path, current.encode(), 0o644)
    m.run(['/bin/systemctl', 'daemon-reload'])


class Transaction:
    def __init__(self, host, journal, checkpoint=lambda phase: None):
        self.host, self.j, self.checkpoint = host, journal, checkpoint

    def phase(self, phase, **fields):
        self.j.save(phase=phase, **fields)
        self.checkpoint(phase)

    def prepare(self, inputs):
        m.require(not self.j.data or self.j.data['phase'] == 'complete', 'finish interrupted maintenance first')
        plan = self.host.preflight(inputs)
        self.j.begin('upgrade', plan, untouched=True)
        # A durable fencing intent precedes all external effects. Before a cold
        # snapshot exists, resume can only cancel and restart the unchanged source.
        fields = self.host.stage(inputs, self.j)
        self.j.save(**fields)
        self.host.fence(plan, self.j.data['id'])
        plan = self.host.recheck(self.j.data)
        self.phase('quiescing', plan=plan, untouched=False)
        self.host.quiesce(plan)
        self.phase('snapshotting')
        result = self.host.snapshot(self.j.data)
        self.phase('awaiting-copy', **result)
        return self.status()

    def accept_receipt(self, path):
        m.require(self.j.data and self.j.data['kind'] == 'upgrade', 'no upgrade transaction exists')
        m.require(self.j.data['phase'] == 'awaiting-copy', 'upgrade is not awaiting a verified copy')
        info = path.lstat()
        m.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 8192
                  and not info.st_mode & 0o077, 'verification receipt must be a private regular file')
        value = json.loads(path.read_text())
        expected = self.j.data['receipt']
        m.require(isinstance(value, dict) and set(value) == set(expected)
                  and hmac.compare_digest(json.dumps(value, sort_keys=True), json.dumps(expected, sort_keys=True)),
                  'copied-archive verification receipt differs')

    def apply(self, receipt):
        self.accept_receipt(receipt)
        self.host.verify_recovery(self.j.data)
        self.phase('applying')
        try:
            self.host.apply(self.j.data)
            self.phase('verifying')
            self.host.verify_target(self.j.data)
        except Exception:
            self.phase('recovering')
            self.recover()
            raise m.MaintenanceError('target failed; source state restored and verified') from None
        # No destructive recovery is legal after this fsynced decision. Any
        # interruption during traffic resumption must finish the same decision.
        self.phase('committed', outcome='target')
        self.finish()
        return self.status()

    def finish(self):
        m.require(self.j.data and self.j.data['kind'] == 'upgrade', 'no upgrade transaction exists')
        m.require(self.j.data['phase'] in DECIDED, 'upgrade has no durable decision')
        if self.j.data['phase'] != 'unfencing':
            self.phase('resuming')
            self.host.resume_held(self.j.data)
            # A crash after opening API writes may only finish traffic startup;
            # it must never replay stale workload replica intent.
            self.phase('unfencing')
        self.host.release(self.j.data)
        self.phase('complete', completedAt=time.time())

    def recover(self):
        m.require(self.j.data and self.j.data['kind'] == 'upgrade', 'no upgrade transaction exists')
        phase = self.j.data['phase']
        m.require(phase not in DECIDED, 'committed writes must not be rewound; resume the recorded decision')
        if phase in ('fencing', 'quiescing', 'snapshotting', 'awaiting-copy'):
            # Target replacement never started. Do not replay an old snapshot or
            # discard writes which were admitted before the mutation fence.
            self.host.cancel(self.j.data)
        else:
            self.host.verify_recovery(self.j.data)
            self.phase('recovering')
            self.host.restore(self.j.data)
            self.phase('recovery-verifying')
            self.host.verify_source(self.j.data)
        self.phase('recovered', outcome='source')
        self.finish()
        return self.status()

    def resume(self):
        m.require(self.j.data and self.j.data['kind'] == 'upgrade', 'no upgrade transaction exists')
        phase = self.j.data['phase']
        if phase in ('complete', 'awaiting-copy'):
            return self.status()
        if phase in DECIDED:
            self.finish()
        else:
            self.recover()
        return self.status()

    def status(self):
        data = self.j.data
        if not data or data['kind'] != 'upgrade':
            return {'state': 'idle'}
        result = {'state': data['phase'], 'transactionID': data['id'], 'outcome': data.get('outcome'),
                  'sourceVersion': data['plan']['identity']['platformVersion'],
                  'targetVersion': data.get('target', {}).get('version')}
        if data['phase'] == 'awaiting-copy':
            result.update(archiveSHA256=data['receipt']['archiveSHA256'], archiveBytes=data['archiveBytes'])
        return result


def finalize(journal):
    """Retain the decision, then free the shared journal for legacy M5 tools.

    Resume of an interrupted finalization only repeats these idempotent metadata
    steps. It never restores data after the recorded decision.
    """
    data = journal.data
    m.require(data and data['kind'] == 'upgrade' and data['phase'] == 'complete', 'upgrade decision is incomplete')
    m.atomic(journal.directory / 'last-upgrade.json', json.dumps(data, sort_keys=True).encode())
    if data['outcome'] == 'source' and data.get('source', {}).get('upgradeProtocol') != 1:
        for service in ('k3s', 'platform-network'):
            path = Path('/etc/systemd/system') / (service + '.service.d/90-platform-maintenance.conf')
            if service == 'platform-network' and not path.exists(): continue
            current = '[Service]\nExecCondition=+/usr/bin/python3 ' + str(UPGRADE_TOOLS / 'upgrade_transaction.py') + ' boot-check --service ' + service + '\n'
            legacy = '[Service]\nExecCondition=+/usr/bin/python3 /usr/local/lib/k8s-internal-platform/maintenance.py boot-check\n'
            m.require(not path.is_symlink() and path.read_text() in (current, legacy), 'foreign source startup guard')
            m.atomic(path, legacy.encode(), 0o644)
        m.run(['/bin/systemctl', 'daemon-reload'])
    journal.path.unlink()
    m.syncdir(journal.directory)
    journal.data = None


def completed(journal):
    path = journal.directory / 'last-upgrade.json'
    if not path.exists() and not path.is_symlink(): return None
    from upgrade import private_json
    data = validate_upgrade_journal(private_json(path, max_bytes=8 * 1024**2))
    m.require(data['phase'] == 'complete', 'archived upgrade decision is incomplete')
    return data


def read_status(directory=m.WORK):
    from upgrade import private_json
    path = directory / 'journal.json'
    try:
        active = m.validate_journal(private_json(path, max_bytes=8 * 1024**2))
    except FileNotFoundError:
        active = None
    if active and active['kind'] == 'upgrade':
        data = active
    else:
        path = directory / 'last-upgrade.json'
        try:
            data = validate_upgrade_journal(private_json(path, max_bytes=8 * 1024**2))
            m.require(data['phase'] == 'complete', 'incomplete archived upgrade')
        except FileNotFoundError:
            data = None
    result = {'state': 'idle'} if data is None else {
        'state': data['phase'], 'outcome': data.get('outcome'), 'transactionID': data['id'],
        'sourceVersion': data['plan']['identity']['platformVersion'], 'targetVersion': data.get('target', {}).get('version')}
    if data and data['phase'] == 'awaiting-copy':
        result.update(archiveSHA256=data['receipt']['archiveSHA256'], archiveBytes=data['archiveBytes'])
    if active and active['kind'] != 'upgrade': result['otherMaintenance'] = {key: active[key] for key in ('kind', 'phase')}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('status', 'resume', 'recover', 'cleanup', 'install-tools'):
        commands.add_parser(name)
    boot = commands.add_parser('boot-check'); boot.add_argument('--service', choices=('k3s', 'platform-network'), required=True)
    apply = commands.add_parser('apply'); apply.add_argument('--receipt', type=Path, required=True)
    prepare = commands.add_parser('prepare')
    for name in ('bundle', 'source-bundle', 'source-checksum', 'output'):
        prepare.add_argument('--' + name, type=Path, required=True)
    prepare.add_argument('--recipient', required=True)
    args = parser.parse_args()
    m.require(os.geteuid() == 0 and sys.platform == 'linux', 'upgrade requires root on Linux')
    os.umask(0o077)
    if args.command == 'boot-check':
        m.require(boot_allowed(args.service), 'interrupted upgrade requires explicit resume')
        return
    if args.command == 'status':
        print(json.dumps(read_status(), sort_keys=True))
        return
    if args.command == 'prepare' and Path(__file__).parent != UPGRADE_TOOLS:
        # Bootstrap from a checksummed target installer without holding the
        # shared lock across service launch. The service repeats preflight under
        # its own lock. Its entire process tree is killed if the coordinator dies.
        journal = m.Journal(m.WORK)
        try:
            m.require(not journal.data or journal.data['phase'] == 'complete', 'finish interrupted maintenance first')
            from upgrade_host import UpgradeHost
            UpgradeHost(journal).preflight(args)
            install_tools(Path(__file__).parent)
        finally:
            journal.close()
        os.execv('/usr/local/sbin/platform-upgrade', ['platform-upgrade', *sys.argv[1:]])
    if args.command not in ('status', 'install-tools'):
        groups = Path('/proc/self/cgroup').read_text().splitlines()
        m.require(any(line.rsplit(':', 1)[-1].endswith('/platform-upgrade.service') for line in groups),
                  'run the transaction through sudo platform-upgrade')
    j = m.Journal(m.WORK)
    try:
        if args.command == 'install-tools':
            m.require(not j.data or j.data['phase'] == 'complete', 'finish interrupted maintenance first')
            install_tools(Path(__file__).parent)
            return
        from upgrade_host import UpgradeHost
        host = UpgradeHost(j)
        engine = Transaction(host, j)
        if args.command == 'prepare':
            m.require(not j.data or j.data['phase'] == 'complete', 'finish interrupted maintenance first')
            result = engine.prepare(args)
        elif args.command == 'apply': result = engine.apply(args.receipt)
        elif args.command == 'resume': result = engine.resume()
        elif args.command == 'recover': result = engine.recover()
        elif args.command == 'cleanup':
            m.require(not j.data or j.data['phase'] == 'complete', 'finish interrupted maintenance first')
            record = j.data if j.data and j.data['kind'] == 'upgrade' else completed(j)
            m.require(record and record['phase'] == 'complete', 'cleanup requires a completed upgrade')
            host.cleanup(record); record['work'] = None
            m.atomic(j.directory / 'last-upgrade.json', json.dumps(record, sort_keys=True).encode())
            if j.data and j.data['kind'] == 'upgrade': j.save(work=None)
            result = {'state': 'complete', 'stagingRemoved': True, 'outcome': record['outcome']}
        else: raise m.MaintenanceError('unsupported upgrade command')
        if j.data and j.data['kind'] == 'upgrade' and j.data['phase'] == 'complete': finalize(j)
        print(json.dumps(result, sort_keys=True))
    finally:
        j.close()


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt):
        # No exception values, command arguments, configuration or private paths.
        print('Upgrade did not complete. Inspect sudo platform-upgrade status; use resume or recover. '
              'Keep recovery files and the off-device copy.', file=sys.stderr)
        sys.exit(1)
