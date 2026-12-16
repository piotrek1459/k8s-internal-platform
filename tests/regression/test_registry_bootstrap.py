"""Registry creation must select the reviewed image rather than k3d's Hub default."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PINS = dict(line.split('=', 1) for line in (ROOT / 'dev/versions.env').read_text().splitlines()
            if line and not line.startswith('#'))


class RegistryBootstrapTests(unittest.TestCase):
    def test_buildkit_is_pinned_across_release_and_bundle_builders(self):
        import importlib.util
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        self.assertRegex(PINS['BUILDKIT_IMAGE'], r'^mirror\.gcr\.io/moby/buildkit@sha256:[0-9a-f]{64}$')
        spec = importlib.util.spec_from_file_location('bundle', ROOT / 'tests/e2e/bundle.py')
        bundle = importlib.util.module_from_spec(spec)
        with patch('sys.path', [str(ROOT / 'tests/e2e'), *sys.path]):
            spec.loader.exec_module(bundle)
        env = SimpleNamespace(name='fixture', version='0.2.6', builders=[],
                              run=Mock(side_effect=[SimpleNamespace(stdout='x86_64'), None, StopIteration]))
        with self.assertRaises(StopIteration):
            bundle.verify_bundle_installation(env)
        args = env.run.call_args_list[1].args
        self.assertEqual(args[args.index('--driver-opt') + 1], 'image=' + PINS['BUILDKIT_IMAGE'])
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        self.assertIn('source dev/versions.env', workflow)
        self.assertIn('image=${BUILDKIT_IMAGE:?}', workflow)
        self.assertIn('driver-opts: image=${{ steps.buildkit.outputs.image }}', workflow)

    def launcher(self, mode):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); log = root / 'calls'; inspect = root / 'inspect.json'
            labels = {'k3d.role': 'different' if mode == 'foreign' else 'registry'}
            inspect.write_text(json.dumps([{'Config': {'Labels': labels}, 'HostConfig': {
                'PortBindings': {'5000/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '5002'}]}}}]))
            script = '''source "$1"
configure
docker() {
    if [[ "$1" == inspect ]]; then
        [[ "$FIXTURE_MODE" != missing && "$FIXTURE_MODE" != failed-create ]] || return 1
        cat "$FIXTURE_INSPECT"
    else
        printf 'docker' >> "$FIXTURE_LOG"
        printf ' %s' "$@" >> "$FIXTURE_LOG"
        printf '\\n' >> "$FIXTURE_LOG"
    fi
}
k3d() {
    printf 'k3d' >> "$FIXTURE_LOG"
    printf ' %s' "$@" >> "$FIXTURE_LOG"
    printf '\\n' >> "$FIXTURE_LOG"
    [[ "$FIXTURE_MODE" != failed-create ]] || return 23
}
ensure_registry
'''
            env = dict(os.environ, FIXTURE_MODE=mode, FIXTURE_LOG=str(log), FIXTURE_INSPECT=str(inspect),
                       PLATFORM_CLUSTER_NAME='registry-contract', PLATFORM_REGISTRY_PORT='5002',
                       PLATFORM_API_PORT='6446', PLATFORM_UI_PORT='8080', PLATFORM_APP_PORT='8081')
            env.pop('PLATFORM_LAN_TEST_PORT', None)
            result = subprocess.run(['bash', '-c', script, str(ROOT / 'scripts/registry-test'), str(ROOT / 'scripts/platform.sh')],
                                    capture_output=True, text=True, timeout=10, env=env)
            return result, log.read_text().splitlines() if log.exists() else []

    def test_creation_uses_pinned_public_image_and_loopback_binding(self):
        result, calls = self.launcher('missing')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['k3d registry create registry-contract-registry --image ' +
                                PINS['REGISTRY_IMAGE'] + ' --port 127.0.0.1:5002'])
        self.assertRegex(PINS['REGISTRY_IMAGE'], r'^public\.ecr\.aws/docker/library/registry:2\.8\.3@sha256:[0-9a-f]{64}$')

    def test_existing_owned_registry_is_started_without_recreation(self):
        result, calls = self.launcher('existing')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['docker start k3d-registry-contract-registry'])

    def test_foreign_registry_is_rejected_without_starting_or_replacing_it(self):
        result, calls = self.launcher('foreign')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Existing container is not a k3d registry', result.stderr)
        self.assertEqual(calls, [])

    def test_registry_creation_failure_is_not_retried_or_hidden(self):
        result, calls = self.launcher('failed-create')
        self.assertEqual(result.returncode, 23)
        self.assertEqual(len(calls), 1)

    def test_manual_baseline_uses_the_same_pin_and_propagates_creation_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); log = root / 'calls'
            stub = '''#!/usr/bin/env python3
import json,os,pathlib,sys
command=pathlib.Path(sys.argv[0]).name
args=sys.argv[1:]
if command=='k3d':
    if args==['registry','list','-o','json']: print('[]')
    elif args[:2]==['registry','create']:
        pathlib.Path(os.environ['FIXTURE_LOG']).write_text(json.dumps(args))
        sys.exit(23)
    else: sys.exit(99)
'''
            for name in ('docker', 'k3d', 'kubectl'):
                path = root / name; path.write_text(stub); path.chmod(0o755)
            env = dict(os.environ, PATH=str(root)+os.pathsep+os.environ['PATH'], FIXTURE_LOG=str(log))
            result = subprocess.run(['bash', str(ROOT / 'tests/integration/cluster.sh'), 'up'],
                                    env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 23, result.stderr)
            self.assertEqual(json.loads(log.read_text()), ['registry', 'create', 'platform-registry',
                             '--image', PINS['REGISTRY_IMAGE'], '--port', '5001'])


if __name__ == '__main__':
    unittest.main()
