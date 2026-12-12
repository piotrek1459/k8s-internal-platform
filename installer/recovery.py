"""Strict verification of decrypted maintenance payloads before target mutation.

This module does not decrypt, extract, stop services or restore a host. The host
maintenance orchestrator must supply a private decrypted stream and the expected
same-release target identity. A verified payload alone is not restore acceptance.
"""
import hashlib
import json
from pathlib import PurePosixPath
import re
import tarfile

COMPONENTS = frozenset({'host.tar', 'k3s.tar', 'volumes.tar'})
IDENTITY = frozenset({'platformVersion', 'platformCommit', 'k3sVersion',
                      'architecture', 'nodeName', 'installationID'})
MAX_MANIFEST = 64 * 1024


class InvalidBackup(ValueError):
    """The payload cannot be used for recovery."""


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidBackup('duplicate manifest field')
        result[key] = value
    return result


def _safe_name(name):
    path = PurePosixPath(name)
    if not name or path.is_absolute() or '..' in path.parts or '\\' in name:
        raise InvalidBackup('unsafe archive path')
    if str(path) != name.rstrip('/') or name.startswith('./'):
        raise InvalidBackup('noncanonical archive path')


def _component(stream):
    # No extraction happens here. Reject special files and links before a later
    # restore can encounter a symlink ancestor or write outside staging.
    seen = {}
    try:
        with tarfile.open(fileobj=stream, mode='r|') as archive:
            for entry in archive:
                _safe_name(entry.name)
                name = entry.name.rstrip('/')
                if name in seen:
                    raise InvalidBackup('duplicate component member')
                seen[name] = entry.isdir()
                if entry.issparse() or not (entry.isfile() or entry.isdir()):
                    raise InvalidBackup('unsupported component member type')
                if entry.mode & 0o4000 or (entry.mode & 0o2000 and not entry.isdir()):
                    raise InvalidBackup('set-ID archive member')
                if entry.isfile():
                    with archive.extractfile(entry) as content:
                        for _ in iter(lambda: content.read(1024 * 1024), b''):
                            pass
            for name in seen:
                for parent in PurePosixPath(name).parents:
                    if str(parent) in seen and not seen[str(parent)]:
                        raise InvalidBackup('file used as directory ancestor')
            if not seen:
                raise InvalidBackup('empty backup component')
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise InvalidBackup('unreadable component archive') from exc


def verify_payload(stream, expected_identity, max_bytes):
    """Verify every component and exact target identity without extracting files.

    Input is a seekable uncompressed envelope tar, obtained after authenticated
    decryption. max_bytes bounds declared aggregate component size; the caller
    separately checks real staging/target free space and writer quiescence.
    """
    if set(expected_identity) != IDENTITY or type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError('complete target identity and positive byte budget required')
    try:
        with tarfile.open(fileobj=stream, mode='r:') as archive:
            entries = []
            for entry in archive:
                entries.append(entry)
                if len(entries) > 4:
                    raise InvalidBackup("unexpected payload member count")
            if len(entries) != 4 or {e.name for e in entries} != COMPONENTS | {'manifest.json'}:
                raise InvalidBackup('incomplete or unexpected payload members')
            if any(not e.isfile() for e in entries):
                raise InvalidBackup('payload members must be regular files')
            manifest_entry = archive.getmember('manifest.json')
            if not 0 < manifest_entry.size <= MAX_MANIFEST:
                raise InvalidBackup('manifest size outside bounds')
            manifest = json.loads(archive.extractfile(manifest_entry).read(), object_pairs_hook=_object)
            if not isinstance(manifest, dict) or set(manifest) != IDENTITY | {'formatVersion', 'components', 'plan'}:
                raise InvalidBackup('unsupported manifest fields')
            if type(manifest['formatVersion']) is not int or manifest['formatVersion'] != 1:
                raise InvalidBackup('unsupported backup format')
            if any(type(manifest[k]) is not str or not manifest[k] or manifest[k] != expected_identity[k] for k in IDENTITY):
                raise InvalidBackup('backup and target identity differ')
            if not re.fullmatch(r'[0-9a-f]{40}', manifest['platformCommit']):
                raise InvalidBackup('invalid source identity')
            if not isinstance(manifest['plan'], dict):
                raise InvalidBackup('invalid snapshot plan')
            components = manifest['components']
            if not isinstance(components, dict) or set(components) != COMPONENTS:
                raise InvalidBackup('incomplete component manifest')
            if sum(archive.getmember(n).size for n in COMPONENTS) > max_bytes:
                raise InvalidBackup('payload exceeds byte budget')
            for name in sorted(COMPONENTS):
                spec = components[name]
                member = archive.getmember(name)
                if not isinstance(spec, dict) or set(spec) != {'bytes', 'sha256'}:
                    raise InvalidBackup('invalid component descriptor')
                if type(spec['bytes']) is not int or spec['bytes'] != member.size:
                    raise InvalidBackup('component size mismatch')
                if not isinstance(spec['sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', spec['sha256']):
                    raise InvalidBackup('invalid component digest')
                digest = hashlib.sha256()
                with archive.extractfile(member) as content:
                    for block in iter(lambda: content.read(1024 * 1024), b''):
                        digest.update(block)
                if digest.hexdigest() != spec['sha256']:
                    raise InvalidBackup('component checksum mismatch')
                with archive.extractfile(member) as content:
                    _component(content)
            return manifest
    except (tarfile.TarError, EOFError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InvalidBackup('unreadable backup payload') from exc
