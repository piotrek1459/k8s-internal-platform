"""Recovery input refusal before any extraction or target mutation."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import unittest

spec = importlib.util.spec_from_file_location('recovery', Path(__file__).resolve().parents[2] / 'installer/recovery.py')
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)
IDENTITY = dict(platformVersion='0.1.17', platformCommit='a'*40, k3sVersion='v1.36.5+k3s1',
                architecture='arm64', nodeName='fixture', installationID='fixture-identity')


def tar(entries):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w') as archive:
        for name, value in entries:
            item = tarfile.TarInfo(name)
            if not isinstance(value, tuple):
                item.size = len(value); archive.addfile(item, io.BytesIO(value))
            else:
                item.type = value[0]; item.linkname = 'outside'; archive.addfile(item)
    return out.getvalue()


def payload(component=None, change=None):
    component = component if component is not None else tar([('data/state.db', b'fixture')])
    parts = {n: component for n in recovery.COMPONENTS}
    manifest = dict(IDENTITY, formatVersion=1, plan={}, components={n: {'bytes': len(v), 'sha256': hashlib.sha256(v).hexdigest()} for n,v in parts.items()})
    if change: change(manifest)
    return tar([('manifest.json', json.dumps(manifest).encode()), *parts.items()])


class RecoveryPayloadTests(unittest.TestCase):
    def verify(self, value, **kw):
        return recovery.verify_payload(io.BytesIO(value), kw.get('identity', IDENTITY), kw.get('budget', 1024*1024))

    def test_complete_payload_returns_verified_identity(self):
        self.assertEqual(self.verify(payload())['platformCommit'], IDENTITY['platformCommit'])

    def test_wrong_release_architecture_node_or_installation_refused(self):
        for key in recovery.IDENTITY:
            with self.subTest(key=key), self.assertRaises(recovery.InvalidBackup):
                self.verify(payload(), identity={**IDENTITY, key: 'different'})

    def test_mismatch_and_malformed_digests_refused(self):
        for value in ['0'*64, 'invalid']:
            with self.subTest(value=value), self.assertRaises(recovery.InvalidBackup):
                self.verify(payload(change=lambda m: m['components']['host.tar'].update(sha256=value)))

    def test_missing_extra_duplicate_and_link_envelope_members_refused(self):
        raw = payload()
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            entries = [(e.name, archive.extractfile(e).read()) for e in archive]
        variants = [entries[:-1], entries+[('extra', b'')], entries+[entries[0]],
                    [(n, (tarfile.SYMTYPE,) if n=='host.tar' else v) for n,v in entries]]
        for entries in variants:
            with self.subTest(entries=len(entries)), self.assertRaises(recovery.InvalidBackup):
                self.verify(tar(entries))

    def test_component_paths_links_special_files_and_duplicates_refused(self):
        for entries in [[('../escape', b'x')], [('/absolute', b'x')], [('a//b', b'x')],
                        [('link', (tarfile.SYMTYPE,))], [('link', (tarfile.LNKTYPE,))],
                        [('device', (tarfile.CHRTYPE,))], [('same', b'a'), ('same', b'b')],
                        [('parent', b'x'), ('parent/child', b'y')], []]:
            with self.subTest(entries=entries), self.assertRaises(recovery.InvalidBackup):
                self.verify(payload(component=tar(entries)))

    def test_manifest_field_budget_and_truncation_refusals(self):
        for change in [lambda m: m.update(formatVersion=True), lambda m: m.update(password='must not be accepted'),
                       lambda m: m['components']['host.tar'].update(bytes=True)]:
            with self.assertRaises(recovery.InvalidBackup): self.verify(payload(change=change))
        with self.assertRaises(recovery.InvalidBackup): self.verify(payload(), budget=1)
        with self.assertRaises(recovery.InvalidBackup): self.verify(payload()[:600])

    def test_group_inheriting_directories_are_valid_but_privileged_files_are_not(self):
        def component(mode, directory):
            out=io.BytesIO()
            with tarfile.open(fileobj=out,mode='w') as archive:
                entry=tarfile.TarInfo('data');entry.type=tarfile.DIRTYPE if directory else tarfile.REGTYPE
                entry.mode=mode;archive.addfile(entry)
            return out.getvalue()
        for mode in (0o2770,0o3770):
            self.verify(payload(component=component(mode,True)))
        for mode,directory in ((0o2640,False),(0o4640,False),(0o4770,True)):
            with self.subTest(mode=mode,directory=directory),self.assertRaises(recovery.InvalidBackup):
                self.verify(payload(component=component(mode,directory)))

    def test_duplicate_manifest_fields_refused(self):
        raw = b'{"formatVersion":1,"formatVersion":1}'
        entries = [('manifest.json', raw)] + [(n, b'x') for n in recovery.COMPONENTS]
        with self.assertRaises(recovery.InvalidBackup): self.verify(tar(entries))


if __name__ == '__main__': unittest.main()
