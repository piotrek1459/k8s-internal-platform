"""Bounded upgrade recovery envelope and independent copied-archive verifier.

No host service control or extraction into original filesystem paths occurs here.
The standalone release verifier embeds this module and recovery.py.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile

from recovery import InvalidBackup, _component, _object, verify_payload

MEMBERS = {'manifest.json', 'payload.tar', 'tools.tar', 'source-bundle.tar.gz', 'workloads.oci.tar'}
MONITORING_TOOLS = ('monitoring.py', 'monitoring_profile.py', 'monitoring_setup.py')
TOOL_NAMES = {*MONITORING_TOOLS, 'maintenance.py', 'recovery.py', 'home.py'}
MAX_BYTES = 64 * 1024**3


def require(value, message):
    if not value:
        raise InvalidBackup(message)


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def describe(path):
    return {'bytes': path.stat().st_size, 'sha256': digest(path)}


def create(destination, files, fields):
    require(set(files) == MEMBERS - {'manifest.json'}, 'incomplete recovery inputs')
    manifest = {**fields, 'formatVersion': 1,
                'components': {name: describe(path) for name, path in files.items()}}
    raw = json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()
    with destination.open('xb') as output, tarfile.open(fileobj=output, mode='w') as archive:
        info = tarfile.TarInfo('manifest.json'); info.size = len(raw); info.mode = 0o600
        archive.addfile(info, io.BytesIO(raw))
        for name, path in files.items():
            info = tarfile.TarInfo(name); info.size = path.stat().st_size; info.mode = 0o600
            with path.open('rb') as stream:
                archive.addfile(info, stream)
    with destination.open('rb') as stream:
        os.fsync(stream.fileno())
    return manifest


def verify(envelope, directory, max_bytes=MAX_BYTES):
    """Verify hashes, bounded structure, source payload and actual SQLite copies."""
    require(0 < envelope.stat().st_size <= max_bytes, 'recovery envelope exceeds byte budget')
    with tarfile.open(envelope, 'r:') as outer:
        members = []
        for member in outer:
            members.append(member)
            require(len(members) <= len(MEMBERS), 'unexpected recovery envelope members')
        require(len(members) == len(MEMBERS) and {m.name for m in members} == MEMBERS
                and all(m.isfile() and not m.issparse() for m in members), 'invalid recovery envelope members')
        require(sum(m.size for m in members) <= max_bytes, 'recovery envelope exceeds byte budget')
        member = outer.getmember('manifest.json')
        require(0 < member.size <= 1024 * 1024, 'invalid upgrade manifest size')
        raw = outer.extractfile(member).read()
        manifest = json.loads(raw, object_pairs_hook=_object)
        require(isinstance(manifest, dict) and set(manifest) == {
            'formatVersion', 'transactionID', 'source', 'target', 'proof', 'components'}, 'invalid upgrade manifest')
        require(type(manifest['formatVersion']) is int and manifest['formatVersion'] == 1
                and re.fullmatch(r'[0-9a-f]{32}', manifest['transactionID'])
                and re.fullmatch(r'[0-9a-f]{64}', manifest['proof']), 'invalid upgrade envelope identity')
        require(set(manifest['components']) == MEMBERS - {'manifest.json'}, 'invalid upgrade components')
        for name, spec in manifest['components'].items():
            entry = outer.getmember(name)
            require(set(spec) == {'bytes', 'sha256'} and type(spec['bytes']) is int
                    and spec['bytes'] == entry.size and re.fullmatch(r'[0-9a-f]{64}', spec['sha256']),
                    'invalid upgrade component descriptor')
            path = directory / name
            with outer.extractfile(entry) as source, path.open('xb') as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
            require(digest(path) == spec['sha256'], 'upgrade component checksum mismatch')
    with (directory / 'payload.tar').open('rb') as stream:
        source = verify_payload(stream, manifest['source'], max_bytes)
    with tarfile.open(directory / 'tools.tar') as tools:
        entries = []
        for entry in tools:
            entries.append(entry)
            require(len(entries) <= len(TOOL_NAMES), 'unexpected source helper members')
        require(len(entries) == len({m.name for m in entries})
                and {'maintenance.py', 'recovery.py'} <= {m.name for m in entries} <= TOOL_NAMES
                and all(m.isfile() and not m.issparse() and 0 < m.size <= 2 * 1024**2 for m in entries),
                'invalid source helper archive')
        with (directory / 'tools.tar').open('rb') as stream:
            _component(stream)
    # Validate databases with fixed staging filenames; original paths are never
    # extracted. WAL/SHM are copied as a coherent cold snapshot alongside each DB.
    with tarfile.open(directory / 'payload.tar') as payload:
        for kind, original, local in (
                ('volumes.tar', source['plan']['database'].lstrip('/'), 'platform.db'),
                ('k3s.tar', 'var/lib/rancher/k3s/server/db/state.db', 'cluster.db')):
            with payload.extractfile(kind) as stream, tarfile.open(fileobj=stream) as component:
                for suffix in ('', '-wal', '-shm'):
                    try:
                        item = component.getmember(original + suffix)
                    except KeyError:
                        require(bool(suffix), 'database absent from recovery envelope')
                        continue
                    with component.extractfile(item) as source_db, (directory / (local + suffix)).open('xb') as output:
                        shutil.copyfileobj(source_db, output, 1024 * 1024)
            with contextlib.closing(sqlite3.connect((directory / local).as_uri() + '?mode=ro', uri=True)) as db:
                require(db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'recovery database integrity failure')
    target = manifest['target']
    require(isinstance(target, dict) and set(target) == {'version', 'commit', 'architecture'}
            and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', target['version'])
            and re.fullmatch(r'[0-9a-f]{40}', target['commit'])
            and target['architecture'] in ('arm64', 'amd64'), 'invalid recovery target identity')
    return manifest, hashlib.sha256(raw).hexdigest()


def receipt(manifest, manifest_sha256, archive_sha256):
    return {'formatVersion': 1, 'transactionID': manifest['transactionID'],
            'sourceCommit': manifest['source']['platformCommit'], 'targetCommit': manifest['target']['commit'],
            'archiveSHA256': archive_sha256, 'manifestSHA256': manifest_sha256, 'proof': manifest['proof']}


def main():
    parser = argparse.ArgumentParser(description='Verify a copied encrypted upgrade archive on a separate trusted device.')
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--identity', type=Path, required=True, help='Private age identity; keep it off the platform host.')
    parser.add_argument('--expected-sha256', required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    args = parser.parse_args()
    os.umask(0o077)
    require(re.fullmatch(r'[0-9a-f]{64}', args.expected_sha256)
            and digest(args.archive) == args.expected_sha256, 'copied encrypted archive checksum differs')
    with tempfile.TemporaryDirectory(prefix='platform-upgrade-copy-') as name:
        directory = Path(name)
        require(shutil.disk_usage(directory).free > args.archive.stat().st_size * 3 + 128 * 1024**2,
                'insufficient verifier staging space')
        # A regular bounded output avoids collecting a decrypted archive in RAM.
        envelope = directory / 'envelope.tar'
        import resource
        def limits(): resource.setrlimit(resource.RLIMIT_FSIZE, (args.max_bytes, args.max_bytes))
        result = subprocess.run(['age', '--decrypt', '--identity', str(args.identity), '--output', str(envelope), str(args.archive)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3600, preexec_fn=limits)
        require(result.returncode == 0, 'archive decryption failed')
        manifest, sha = verify(envelope, directory, args.max_bytes)
        raw = json.dumps(receipt(manifest, sha, args.expected_sha256), sort_keys=True).encode() + b'\n'
        # Exclusive publication: never replace an existing verification receipt.
        with args.receipt.open('xb') as output:
            output.write(raw); output.flush(); os.fsync(output.fileno())
    print('Copied archive verified. Transfer the private receipt to the platform host; retain this archive and identity separately.')


if __name__ == '__main__':
    try:
        main()
    except (InvalidBackup, ValueError, KeyError, TypeError, OSError, sqlite3.Error, tarfile.TarError, subprocess.SubprocessError):
        raise SystemExit('Upgrade copy verification failed; no host state was changed. Check the checksum, identity, archive and available disk space.')
