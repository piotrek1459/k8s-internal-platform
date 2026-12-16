#!/usr/bin/env python3
"""Read-only upgrade compatibility assessment; never executes an upgrade."""
import argparse
import grp
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys

VERSION = r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
DIGEST = r'sha256:[0-9a-f]{64}'
ENVIRONMENT = {'version': 'PLATFORM_VERSION', 'commit': 'PLATFORM_COMMIT',
               'architecture': 'PLATFORM_ARCH', 'k3s': 'K3S_VERSION', 'helm': 'HELM_VERSION'}


class AssessmentError(ValueError):
    """A fixed, non-secret diagnostic that may be shown to an operator."""


def require(condition, message):
    if not condition:
        raise AssessmentError(message)


def build_contract(root):
    """Fingerprint unchanged state/execution inputs, not a migration promise.

    This deliberately conservative identity includes the Helm adapter, domain
    types and pinned Go dependencies as well as chart bytes. It is not Helm's
    serialized chart-artifact digest; live frozen revisions require an additional
    check before an executable upgrade is supported.
    """
    root = Path(root)
    migrations = sorted((root / 'broker/internal/store/migrations').glob('*.sql'))
    require(bool(migrations), 'no SQLite migrations found')
    files = [root / 'broker/go.mod', root / 'broker/go.sum']
    for folder in ('helm', 'platform'):
        files.extend(p for p in (root / 'broker/internal' / folder).rglob('*')
                     if p.is_file() and not p.name.endswith('_test.go'))
    records = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
               for p in sorted(files)}
    return {'formatVersion': 1,
            'migrations': [{'name': p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                           for p in migrations],
            'applicationExecution': 'sha256:' + hashlib.sha256(
                json.dumps(records, sort_keys=True, separators=(',', ':')).encode()).hexdigest()}


# v0.2.1 predates installed release.json. Its exact, published source identity
# and independently derived contract are retained in the reviewed baseline file.
# No version range or inferred semantic-version compatibility is accepted.
def source_metadata(state, baselines, environment):
    path = state / 'release.json'
    if path.exists() or path.is_symlink():
        value = private_json(path)
        require(isinstance(value, dict), 'invalid installed release metadata')
        if 'upgradeCompatibility' in value:
            return value, 'installed-release-metadata'
        require(all(value.get(key) == environment.get(name) for key, name in ENVIRONMENT.items()),
                'legacy installed metadata differs from release.env')
    require(isinstance(baselines, list) and all(isinstance(item, dict) for item in baselines),
            'invalid reviewed source baselines')
    matches = [item for item in baselines if all(item.get(key) == environment.get(value)
                                                for key, value in ENVIRONMENT.items())]
    require(len(matches) == 1, 'source release has no reviewed compatibility metadata')
    return matches[0], 'reviewed-legacy-source'


def private_json(path, max_bytes=1024 * 1024):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
            and info.st_nlink == 1 and not info.st_mode & 0o077 and info.st_size <= max_bytes,
            'unsafe installed metadata or maintenance journal')
    return json.loads(path.read_text())


def validate_state_directory(state):
    info = state.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid(),
            'unsafe installation state directory')
    mode = stat.S_IMODE(info.st_mode)
    if mode == 0o700:
        return
    # home.credentials deliberately grants its restricted account read/
    # traversal access. It never grants group writes or access to other users.
    require(mode == 0o750, 'unsafe installation state directory')
    try:
        gid = grp.getgrnam('kip-network').gr_gid
    except KeyError:
        raise AssessmentError('home network service group is missing') from None
    require(info.st_gid == gid, 'home state directory has an unexpected group')
    home = state / 'home.json'
    file_info = home.lstat()
    require(stat.S_ISREG(file_info.st_mode) and file_info.st_uid == os.geteuid()
            and file_info.st_gid == gid and file_info.st_nlink == 1
            and stat.S_IMODE(file_info.st_mode) == 0o640,
            'unsafe home configuration ownership or permissions')
    config = json.loads(home.read_text())
    require(isinstance(config, dict) and config.get('profile') in ('home-http', 'home-https'),
            'state directory group access requires a managed home profile')


def validate_metadata(metadata, environment):
    require(isinstance(metadata, dict), 'invalid release metadata')
    require(all(metadata.get(key) == environment.get(value) for key, value in ENVIRONMENT.items()),
            'release metadata differs from release.env')
    require(re.fullmatch(VERSION, metadata.get('version', '')) is not None
            and re.fullmatch(r'[0-9a-f]{40}', metadata.get('commit', '')) is not None
            and metadata.get('architecture') in ('amd64', 'arm64')
            and re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+\+k3s[0-9]+', metadata.get('k3s', '')) is not None
            and re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', metadata.get('helm', '')) is not None,
            'invalid release identity or component pins')
    images = metadata.get('images')
    require(isinstance(images, dict) and isinstance(images.get('platform'), str)
            and re.fullmatch(r'platform\.local/platform-broker@sha256:[0-9a-f]{64}', images['platform']) is not None
            and images['platform'] == environment.get('PLATFORM_IMAGE'),
            'platform image differs from the release source metadata')
    contract = metadata.get('upgradeCompatibility')
    require(isinstance(contract, dict) and set(contract) == {'formatVersion', 'migrations', 'applicationExecution'}
            and type(contract['formatVersion']) is int and contract['formatVersion'] == 1,
            'unsupported compatibility contract')
    migrations = contract['migrations']
    require(isinstance(migrations, list) and 0 < len(migrations) <= 1000, 'invalid migration contract')
    for item in migrations:
        require(isinstance(item, dict) and set(item) == {'name', 'sha256'}
                and re.fullmatch(r'[0-9]{4}_[a-z0-9_]+\.sql', item.get('name', '')) is not None
                and re.fullmatch(r'[0-9a-f]{64}', item.get('sha256', '')) is not None,
                'invalid migration contract')
    names = [item['name'] for item in migrations]
    require(names == sorted(set(names)), 'duplicate or unordered migration contract')
    require(re.fullmatch(DIGEST, contract.get('applicationExecution', '')) is not None,
            'invalid application execution contract')
    return contract


def environment(path):
    result = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.partition('=')
        require(separator and key not in result, 'invalid or duplicate release.env entry')
        result[key] = value
    require(all(key in result for key in ENVIRONMENT.values()), 'incomplete installed release identity')
    return result


# Only this published source has a reviewed schema-changing path. Bind the
# entire old contract and the exact additive SQL, not just the file names.
TOKEN_SOURCE_COMMIT = '9c332d4ca9f212609b15e49a558faba87402bc11'
TOKEN_SOURCE_CONTRACT = '7ded56ff66fff1c1484608a4fdbaa925badda6fda5ffaf74836820b9f0cc015c'
TOKEN_MIGRATION = {'name': '0007_machine_tokens.sql',
                   'sha256': 'a20a7c2c40d381021d91ff4a3c368d2713d484e734542f84f3c914e73b47fc99'}


def token_transition(source, target):
    if (source.get('version') != '0.2.5' or source.get('commit') != TOKEN_SOURCE_COMMIT
            or any(type(release.get('upgradeProtocol')) is not int or release['upgradeProtocol'] != 1
                   for release in (source, target))):
        return False
    old = source['upgradeCompatibility']
    fingerprint = hashlib.sha256(json.dumps(old, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return (fingerprint == TOKEN_SOURCE_CONTRACT and
            target['upgradeCompatibility'] == {**old, 'migrations': old['migrations'] + [TOKEN_MIGRATION]})


def assessment(source, target, plan):
    """Return only non-secret observations. A pass is not upgrade authorization."""
    blockers = []
    def check(condition, message):
        if not condition:
            blockers.append(message)
    a = source['upgradeCompatibility']; b = target['upgradeCompatibility']
    check(tuple(map(int, target['version'].split('.'))) > tuple(map(int, source['version'].split('.'))),
          'target must be newer; same-version reruns and downgrades are not upgrades')
    for field in ('architecture', 'k3s', 'helm'):
        check(source[field] == target[field], field + ' changes are outside the first upgrade contract')
    migrate_tokens = token_transition(source, target)
    check(a['migrations'] == b['migrations'] or migrate_tokens,
          'unreviewed SQLite migration change; token migration requires the exact published v0.2.5 source')
    check(a['applicationExecution'] == b['applicationExecution'],
          'application execution inputs changed; frozen revision compatibility is not established')
    identity = plan['identity']
    for field, key in (('version', 'platformVersion'), ('commit', 'platformCommit'),
                       ('architecture', 'architecture'), ('k3s', 'k3sVersion')):
        check(source[field] == identity.get(key), 'live inventory differs from installed ' + field)
    check(plan['schemas'] == [item['name'] for item in a['migrations']],
          'installed SQLite migration ledger differs from the source contract')
    check(all(isinstance(row, list) and len(row) == 2 and isinstance(row[0], str)
              and isinstance(row[1], str) and re.fullmatch(DIGEST, row[1]) for row in plan['charts']),
          'a frozen application revision lacks a valid chart identity')
    return {'formatVersion': 1, 'assessment': 'blocked' if blockers else 'compatible-inputs',
            'upgradeAvailable': False, 'blockers': blockers,
            'migration': TOKEN_MIGRATION['name'] if migrate_tokens else None,
            'source': {key: source[key] for key in ENVIRONMENT},
            'target': {key: target[key] for key in ENVIRONMENT},
            'observed': {'deployments': len(plan['deployments']), 'volumes': len(plan['volumes']),
                         'frozenChartIdentities': len(plan['charts'])},
            'limitations': ['Read-only point-in-time assessment; no maintenance reservation or backup was created.',
                            'Frozen chart artifacts still require live verification.',
                            'This assessment never executes an upgrade; use the separate explicit transaction when supported.']}


def inspect_host(bundle, requested_version, architecture, baselines, host, state, work):
    # Do not instantiate maintenance.Journal: its constructor creates a directory
    # and lock. Inspect existing state without creating host-owned files.
    validate_state_directory(state)
    journal = work / 'journal.json'
    before = private_json(journal) if journal.exists() or journal.is_symlink() else None
    if before is not None:
        from maintenance import validate_journal
        require(validate_journal(before)['phase'] == 'complete', 'finish interrupted maintenance before assessment')
    installed = environment(state / 'release.env')
    source, provenance = source_metadata(state, baselines, installed)
    target = json.loads((bundle / 'release.json').read_text())
    validate_metadata(source, installed)
    validate_metadata(target, environment(bundle / 'release.env'))
    require(target['version'] == requested_version and target['architecture'] == architecture,
            'target does not match the requested version/host architecture')
    plan = host.inventory()  # Kubernetes GETs and SQLite mode=ro; no fence or scaling.
    deployment = host.kube('get', 'deployment', 'platform', '-n', 'platform-system', '-o', 'json')
    containers = deployment['spec']['template']['spec']['containers']
    require(len(containers) == 1 and containers[0]['image'] == installed.get('PLATFORM_IMAGE')
            and deployment.get('status', {}).get('readyReplicas') == 1,
            'live broker image/readiness differs from the installed release')
    readiness = host.kube('get', '--raw', '/api/v1/namespaces/platform-system/services/platform:80/proxy/readyz')
    require(readiness.get('status') == 'ready' and readiness.get('cluster') == 'available',
            'installed broker is not ready')
    fence = Path(plan['database']).parent / '.maintenance'
    require(not fence.exists() and not fence.is_symlink(),
            'a maintenance write fence is present')
    after = private_json(journal) if journal.exists() or journal.is_symlink() else None
    require(before == after, 'maintenance state changed during assessment; retry after maintenance')
    result = assessment(source, target, plan)
    result['sourceProvenance'] = provenance
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', required=True, type=Path)
    parser.add_argument('--version', required=True)
    parser.add_argument('--arch', required=True, choices=('arm64', 'amd64'))
    parser.add_argument('--baselines', required=True, type=Path)
    args = parser.parse_args()
    try:
        from maintenance import Host, STATE, WORK
        require(os.geteuid() == 0, 'upgrade assessment requires root')
        result = inspect_host(args.bundle, args.version, args.arch, json.loads(args.baselines.read_text()),
                              Host(), STATE, WORK)
    except AssessmentError as error:
        result = {'formatVersion': 1, 'assessment': 'blocked', 'upgradeAvailable': False,
                  'blockers': [str(error)]}
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, subprocess.SubprocessError):
        # Exceptions can contain private paths, SQL or host configuration.
        result = {'formatVersion': 1, 'assessment': 'blocked', 'upgradeAvailable': False,
                  'blockers': ['Installed state, target metadata or maintenance inventory could not be verified. '
                               'Check source provenance, completed maintenance and the supported owned-host layout.']}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 2 if result['assessment'] == 'blocked' else 0


if __name__ == '__main__':
    sys.exit(main())
