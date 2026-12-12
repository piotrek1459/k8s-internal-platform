"""Home profile trust/ownership and fail-closed installer guards, without root."""
import base64
import copy
import configparser
import fnmatch
import importlib.util
import json
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('home_network', ROOT/'installer/home.py')
home = importlib.util.module_from_spec(spec)
spec.loader.exec_module(home)


def config(profile='home-http'):
    return {'schemaVersion': 1, 'profile': profile, 'installationID': '123456abcdef',
            'interface': 'eth0', 'address': '192.168.10.5', 'subnet': '192.168.10.0/24',
            'port': 8080 if profile == 'home-http' else 8443,
            'managementHostname': '192.168.10.5' if profile == 'home-http' else 'platform-kip-123456abcdef.local',
            'applicationDomain': 'kip-123456abcdef.local',
            'managementCIDRs': ['192.168.10.0/24'], 'applicationCIDRs': ['192.168.10.0/24']}


class FakeKube:
    def __init__(self):
        self.objects = {}
        self.writes = []

    def find(self, kind, name):
        value = self.objects.get((kind, name))
        return copy.deepcopy(value) if value else None

    def get(self, kind, name=None, **kwargs):
        if kind == 'node': return {'items': [{'spec': {'podCIDR': '10.42.0.0/24'}}]}
        return copy.deepcopy(self.objects[(kind, name)])

    def apply(self, obj):
        self.objects[(obj['kind'].lower(), obj['metadata']['name'])] = copy.deepcopy(obj)
        self.writes.append(copy.deepcopy(obj))

    def replace(self, obj):
        self.apply(obj)


class HomeConfigurationTests(unittest.TestCase):
    def test_explicit_private_interface_selection_and_real_prefix(self):
        interfaces = [{'ifname': 'eth0', 'operstate': 'UP', 'addr_info': [{'family': 'inet', 'scope': 'global', 'local': '192.168.10.5', 'prefixlen': 23}]}]
        self.assertEqual(home.select_network(interfaces), {'interface': 'eth0', 'address': '192.168.10.5', 'subnet': '192.168.10.0/23'})
        duplicate = copy.deepcopy(interfaces[0]);duplicate['ifname'] = 'wlan0'
        with self.assertRaisesRegex(ValueError, 'select_one'):
            home.select_network(interfaces + [duplicate])
        self.assertEqual(home.select_network(interfaces + [duplicate], 'wlan0')['interface'], 'wlan0')
        for address in ('8.8.8.8', '127.0.0.1', '169.254.169.254'):
            interfaces[0]['addr_info'][0]['local'] = address
            with self.assertRaises(ValueError):
                home.select_network(interfaces)

    def test_virtual_and_ambiguous_networks_are_not_guessed(self):
        for name in ('docker0', 'cni0', 'veth1234', 'wg0', 'br-test', 'lo'):
            data = [{'ifname': name, 'operstate': 'UP', 'addr_info': [{'family': 'inet', 'scope': 'global', 'local': '192.168.10.5', 'prefixlen': 24}]}]
            with self.assertRaises(ValueError):
                home.select_network(data)
        with self.assertRaises(ValueError):
            home.select_network([], '../eth0')

    def test_invalid_profiles_names_and_source_ranges_fail_closed(self):
        for override in ({'address': '0.0.0.0'}, {'address': '8.8.8.8'}, {'subnet': '0.0.0.0/0'},
                         {'subnet': '192.168.11.0/24'}, {'profile': 'public'}, {'port': True},
                         {'applicationDomain': 'arbitrary.local'}, {'managementHostname': 'application.local'},
                         {'managementCIDRs': []}, {'applicationCIDRs': ['0.0.0.0/0']},
                         {'managementCIDRs': ['192.168.10.1/24']}, {'interface': '../eth0'}):
            with self.subTest(override=override), self.assertRaises((ValueError, TypeError)):
                home.validate({**config(), **override})
        with self.assertRaisesRegex(ValueError, 'overlaps'):
            home.validate({**config(), 'address': '10.1.2.3', 'managementHostname': '10.1.2.3', 'subnet': '10.0.0.0/8'})
        with self.assertRaises(ValueError):
            home.validate({**config('home-https'), 'port': 8080})

    def test_same_installation_preserves_identity_and_refuses_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            (state/'home.json').write_text(json.dumps(config()))
            args = SimpleNamespace(state=directory, profile='home-http', interface=None, address=None, port=None, management_cidrs=None, application_cidrs=None)
            addresses = [{'ifname': 'eth0', 'operstate': 'UP', 'addr_info': [{'family': 'inet', 'scope': 'global', 'local': '192.168.10.5', 'prefixlen': 24}]}]
            with patch.object(home, 'run', return_value=json.dumps(addresses).encode()):
                self.assertEqual(home.configuration(args), config())
                args.profile = 'home-https'
                with self.assertRaisesRegex(ValueError, 'migration'):
                    home.configuration(args)

    def test_plain_enrollment_has_only_public_routes_and_independent_source_policy(self):
        c = config('home-https')
        policy = {'managementCIDRs': ['192.168.10.5/32'], 'applicationCIDRs': ['192.168.10.0/24']}
        data = home.dynamic(c, policy, '42', 'public-cert-fingerprint')
        self.assertEqual(data['http']['middlewares']['management-source']['ipAllowList']['sourceRange'], policy['managementCIDRs'])
        self.assertEqual(data['http']['middlewares']['application-source']['ipAllowList']['sourceRange'], policy['applicationCIDRs'])
        rule = data['http']['routers']['enrollment']['rule']
        self.assertNotIn('/auth/', rule);self.assertNotIn('PathPrefix(`/`)', rule)
        self.assertIn('Path(`/api/v1/connection`)', rule)
        self.assertEqual(data['http']['routers']['enrollment']['middlewares'], ['enrollment-source'])
        stamp = data['http']['middlewares']['configuration-stamp']['headers']['customResponseHeaders']
        self.assertEqual(stamp['X-Platform-Network-Revision'], '42')
        self.assertNotIn('tls', home.dynamic(config(), config()))

    def test_host_command_failure_does_not_disclose_output(self):
        value = SimpleNamespace(returncode=1, stdout=b'private-credential', stderr=b'private-key')
        with patch.object(home.subprocess, 'run', return_value=value), self.assertRaises(RuntimeError) as error:
            home.run(['openssl', 'test'])
        self.assertEqual(str(error.exception), 'host_command_failed:openssl')

    def test_noninteractive_installation_requires_an_explicit_profile(self):
        result = subprocess.run(['bash', '-c', 'source "$1"; STATE_ROOT="$2"; preflight() { :; }; main --version v0.1.99 --check', 'bash', str(ROOT/'installer/install.sh'), '/path/that/does/not/exist'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Noninteractive installation requires', result.stderr)


class NetworkManagerOwnershipTests(unittest.TestCase):
    def active(self):
        return patch.object(home.subprocess, 'run', return_value=SimpleNamespace(returncode=0))

    def tools(self):
        return patch.object(home.shutil, 'which', return_value='/usr/bin/nmcli')

    def test_host_network_refusal_prevents_k3s_start_or_host_writes(self):
        result = subprocess.run(['bash', '-c', '''
source "$1"
home_tool() { test "$1" = host-network-prepare || exit 98; return 77; }
install() { exit 99; }
systemctl() { exit 99; }
install_k3s
''', 'bash', str(ROOT/'installer/install.sh')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 77, result.stderr)

    def test_device_policy_matches_cni_and_preserves_physical_profiles(self):
        data = configparser.ConfigParser()
        data.read_string(home.NETWORKMANAGER_CNI_CONFIG.decode())
        section = data['device-k8s-internal-platform-cni']
        patterns = [value.removeprefix('interface-name:') for value in section['match-device'].split(';')]
        for name in ('cni0', 'flannel.1', 'veth1234abcd'):
            self.assertTrue(any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns), name)
        for name in ('eth0', 'wlan0', 'enp1s0', 'lo', 'docker0', 'wg0'):
            self.assertFalse(any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns), name)
        self.assertEqual(section['managed'], '0')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = root / 'eth0.nmconnection'
            profile.write_text('physical profile sentinel')
            with self.active(), self.tools(), patch.object(home, 'run') as run:
                home.networkmanager(directory=root / 'conf.d')
                run.assert_called_once_with(['nmcli', 'general', 'reload', 'conf'])
            self.assertEqual(profile.read_text(), 'physical profile sentinel')
            target = root / 'conf.d/90-k8s-internal-platform.conf'
            self.assertEqual(target.read_bytes(), home.NETWORKMANAGER_CNI_CONFIG)
            self.assertEqual(target.stat().st_mode & 0o777, 0o644)

    def test_preflight_is_read_only_and_inactive_networkmanager_is_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'absent/conf.d'
            with self.active(), self.tools(), patch.object(home, 'run') as run:
                home.networkmanager(check_only=True, directory=target)
                run.assert_not_called()
            self.assertFalse(target.exists())
            with patch.object(home.subprocess, 'run', return_value=SimpleNamespace(returncode=3)), patch.object(home, 'run') as run:
                home.networkmanager(directory=target)
                run.assert_not_called()
            self.assertFalse(target.exists())

    def test_foreign_symlink_directory_and_writable_config_are_refused(self):
        for kind in ('foreign', 'symlink', 'directory', 'writable'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                profile = root / 'physical-profile'
                profile.write_text('physical profile sentinel')
                target = root / '90-k8s-internal-platform.conf'
                if kind == 'symlink':
                    target.symlink_to(profile)
                elif kind == 'directory':
                    target.mkdir()
                else:
                    target.write_bytes(home.NETWORKMANAGER_CNI_CONFIG if kind == 'writable' else b'foreign config')
                    if kind == 'writable':
                        target.chmod(0o666)
                with self.active(), self.tools(), patch.object(home, 'run') as run, self.assertRaisesRegex(ValueError, 'networkmanager_config_conflict'):
                    home.networkmanager(directory=root)
                run.assert_not_called()
                self.assertEqual(profile.read_text(), 'physical profile sentinel')

    def test_retry_reloads_an_already_written_config_without_replacing_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.active(), self.tools(), patch.object(home, 'run', side_effect=RuntimeError('host_command_failed:nmcli')), self.assertRaisesRegex(RuntimeError, 'host_command_failed:nmcli'):
                home.networkmanager(directory=root)
            target = root / '90-k8s-internal-platform.conf'
            original = target.stat().st_mtime_ns
            with self.active(), self.tools(), patch.object(home, 'run') as run:
                home.networkmanager(directory=root)
                run.assert_called_once_with(['nmcli', 'general', 'reload', 'conf'])
            self.assertEqual(target.stat().st_mtime_ns, original)

    def test_unknown_daemon_state_and_missing_reload_tool_fail_before_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'absent'
            with patch.object(home.subprocess, 'run', return_value=SimpleNamespace(returncode=1)), self.assertRaisesRegex(RuntimeError, 'networkmanager_status_failed'):
                home.networkmanager(directory=target)
            with patch.object(home.subprocess, 'run', side_effect=subprocess.TimeoutExpired('systemctl', 10)), self.assertRaisesRegex(RuntimeError, 'networkmanager_status_failed'):
                home.networkmanager(directory=target)
            with self.active(), patch.object(home.shutil, 'which', return_value=None), self.assertRaisesRegex(ValueError, 'networkmanager_requires_nmcli'):
                home.networkmanager(directory=target)
            self.assertFalse(target.exists())


class HomePKITests(unittest.TestCase):
    def test_owned_keys_and_setup_are_retained_and_never_enter_values(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory);kube = FakeKube();c = config('home-https')
            home.prepare(c, state, kube)
            original = copy.deepcopy(kube.objects)
            home.prepare(c, state, kube)
            self.assertEqual(kube.objects, original)
            public = json.dumps(home.values(c, state, kube))
            self.assertNotIn(json.loads((state/'setup.json').read_text())['token'], public)
            self.assertNotIn((state/'pki/ca.key').read_text(), public)
            self.assertNotIn('PRIVATE KEY', public)
            self.assertEqual((state/'setup.json').stat().st_mode & 0o777, 0o600)
            # A failed first installation may retain the file but not its Secret.
            del kube.objects[('secret', 'platform-home-bootstrap')]
            home.prepare(c, state, kube)
            self.assertIn(('secret', 'platform-home-bootstrap'), kube.objects)
            (state/'pki/ca.key').unlink();(state/'pki/ca.crt').unlink()
            with self.assertRaisesRegex(ValueError, 'original_ca'):
                home.prepare(c, state, kube)

    def test_exact_app_sans_are_issued_and_removed_without_rotating_ca(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory);runtime = state/'runtime';runtime.mkdir();kube = FakeKube();c = config('home-https')
            home.prepare(c, state, kube)
            ca = (state/'pki/ca.crt').read_bytes()
            app = 'app-notes-kip-123456abcdef.local'
            result = home.renew(c, state, runtime, kube, [app])
            obj = kube.get('secret', 'platform-private-tls')
            leaf = base64.b64decode(obj['data']['tls.crt'])
            check = state/'public-leaf.crt';check.write_bytes(leaf)
            verified = subprocess.run(['openssl', 'verify', '-CAfile', str(state/'pki/ca.crt'), '-verify_hostname', app, str(check)], capture_output=True, text=True)
            self.assertEqual(verified.returncode, 0, verified.stderr)
            self.assertTrue(result['fingerprint'])
            old = copy.deepcopy(obj)
            home.renew(c, state, runtime, kube, [app])
            self.assertEqual(kube.get('secret', 'platform-private-tls'), old)
            home.renew(c, state, runtime, kube, [])
            self.assertNotEqual(kube.get('secret', 'platform-private-tls')['data']['tls.crt'], obj['data']['tls.crt'])
            self.assertEqual((state/'pki/ca.crt').read_bytes(), ca)

    def test_foreign_setup_or_tls_secret_is_never_overwritten(self):
        for name in ('platform-home-bootstrap', 'platform-private-tls'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                state = Path(directory);kube = FakeKube();c = config('home-https')
                home.prepare(c, state, kube)
                kube.objects[('secret', name)]['metadata']['labels']['platform.local/installation-id'] = 'other'
                saved = copy.deepcopy(kube.objects[('secret', name)])
                with self.assertRaisesRegex(ValueError, 'ownership'):
                    home.prepare(c, state, kube)
                self.assertEqual(kube.objects[('secret', name)], saved)


class HomePodNetworkReadinessTests(unittest.TestCase):
    def test_waits_for_the_single_nodes_assigned_pod_network(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            kube = FakeKube()
            home.prepare(config(), state, kube)
            observations = [
                {'items': [{}]},
                {'items': [{'spec': {}}]},
                {'items': [{'spec': {'podCIDR': '10.42.0.0/24'}}]},
            ]
            with patch.object(kube, 'get', side_effect=observations) as get, patch.object(home.time, 'sleep') as sleep:
                result = home.values(config(), state, kube)
            self.assertEqual(result['home']['gatewaySourceAddress'], '10.42.0.1')
            self.assertEqual(get.call_count, 3)
            self.assertEqual(sleep.call_count, 2)

    def test_missing_pod_network_has_a_bounded_actionable_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            kube = FakeKube()
            home.prepare(config(), state, kube)
            with patch.object(kube, 'get', return_value={'items': [{'spec': {}}]}), patch.object(home.time, 'monotonic', side_effect=[0, 30]), self.assertRaisesRegex(RuntimeError, 'managed_pod_network_not_ready'):
                home.values(config(), state, kube)

    def test_assigned_invalid_or_multiple_node_networks_are_not_retried(self):
        cases = [
            ([{'spec': {'podCIDR': '10.99.0.0/24'}}], 'unexpected_managed_pod_network'),
            ([{'spec': {'podCIDR': '10.42.0.0/24'}}] * 2, 'home_requires_one_managed_node'),
        ]
        for nodes, error in cases:
            with self.subTest(nodes=nodes), tempfile.TemporaryDirectory() as directory:
                state = Path(directory)
                kube = FakeKube()
                home.prepare(config(), state, kube)
                with patch.object(kube, 'get', return_value={'items': nodes}), patch.object(home.time, 'sleep') as sleep, self.assertRaisesRegex(ValueError, error):
                    home.values(config(), state, kube)
                sleep.assert_not_called()


class HomeRouteOwnershipTests(unittest.TestCase):
    def fixture(self):
        app = 'app_' + 'a'*16;name = 'app-' + app.replace('_', '-')
        meta = {'name': name, 'uid': 'route-uid', 'labels': {'app.kubernetes.io/part-of': home.OWNER, 'platform.local/app-id': app},
                'annotations': {'meta.helm.sh/release-name': name, 'meta.helm.sh/release-namespace': 'platform-apps',
                                'traefik.ingress.kubernetes.io/router.entrypoints': 'private', 'traefik.ingress.kubernetes.io/router.middlewares': 'application-source@file'}}
        route = {'metadata': copy.deepcopy(meta), 'spec': {'ingressClassName': 'platform-home', 'rules': [{'host': 'app-notes-kip-123456abcdef.local', 'http': {'paths': [{'path': '/', 'backend': {'service': {'name': name, 'port': {'name': 'http'}}}}]}}]}}
        service = {'metadata': copy.deepcopy(meta), 'spec': {'type': 'ClusterIP', 'selector': {'platform.local/app-id': app}}}
        deployment = {'metadata': copy.deepcopy(meta), 'spec': {'selector': {'matchLabels': {'platform.local/app-id': app}}}}
        return route, service, deployment

    def test_only_owned_exact_names_and_backends_are_published(self):
        route, service, deployment = self.fixture()
        names = home.route_names(config(), [route], [service], [deployment])
        self.assertEqual(set(names), {'app-notes-kip-123456abcdef.local'})
        for mutate in (
            lambda r,s,d: r['spec']['rules'][0].update(host='platform-kip-123456abcdef.local'),
            lambda r,s,d: r['spec']['rules'][0].update(host='app-notes-kip-ffffffffffff.local'),
            lambda r,s,d: r['metadata']['annotations'].update({'traefik.ingress.kubernetes.io/router.entrypoints': 'web'}),
            lambda r,s,d: s['spec']['selector'].update({'platform.local/app-id': 'other'}),
            lambda r,s,d: d['metadata']['annotations'].update({'meta.helm.sh/release-name': 'foreign'}),
        ):
            values = copy.deepcopy((route, service, deployment));mutate(*values)
            with self.assertRaises(ValueError):
                home.route_names(config(), [values[0]], [values[1]], [values[2]])

class HostAgentBoundaryTests(unittest.TestCase):
    def test_gateway_ack_requires_real_loaded_policy(self):
        c=config()
        class Response:
            status=403
            def __init__(self,version):self.version=version
            def read(self,n):return b''
            def getheader(self,k):return self.version if k=='X-Platform-Network-Revision' else None
        with patch.object(home.socket,'create_connection'), patch.object(home.http.client,'HTTPConnection') as connection:
            connection.return_value.getresponse.return_value=Response('previous')
            self.assertFalse(home.gateway_ack(c,'/unused','new',''))
            connection.return_value.getresponse.return_value=Response('new')
            self.assertTrue(home.gateway_ack(c,'/unused','new',''))
            connection.return_value.close.assert_called()

    def test_system_service_uses_restricted_account_and_read_only_host(self):
        source=(ROOT/'installer/install.sh').read_text()
        unit=source.split('# Owned by k8s-internal-platform\n[Unit]',1)[1].split('\nUNIT',1)[0]
        for setting in ('User=kip-network','Group=kip-network','ProtectSystem=strict','ProtectHome=true','NoNewPrivileges=true','CapabilityBoundingSet=','RuntimeDirectoryMode=0700'):
            self.assertIn(setting,unit)
        self.assertNotIn('User=root',unit)
        self.assertNotIn('AF_INET6',unit)


class HomeTransientResourceTests(unittest.TestCase):
    def test_incomplete_or_deleting_intent_does_not_remove_other_names(self):
        route,service,deployment=HomeRouteOwnershipTests().fixture()
        c=config('home-https')
        expected={c['managementHostname']}
        self.assertEqual(set(home.route_names(c,[route],[],[deployment])),expected)
        route['metadata']['deletionTimestamp']='now'
        self.assertEqual(set(home.route_names(c,[route],[service],[deployment])),expected)

class StandaloneHomeInstallerTests(unittest.TestCase):
    def test_release_embeds_exact_helper_and_renders_the_selected_version(self):
        import io
        import tarfile
        spec=importlib.util.spec_from_file_location('release_manifest_home',ROOT/'release/manifest.py')
        manifest=importlib.util.module_from_spec(spec);spec.loader.exec_module(manifest)
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            (folder/'install.sh').write_text((ROOT/'installer/install.sh').read_text())
            (folder/'INSTALL.md').write_text((ROOT/'docs/installation.md').read_text())
            for arch in ('amd64','arm64'):
                raw=json.dumps({'version':'9.8.7','architecture':arch}).encode()
                with tarfile.open(folder/('platform-v9.8.7-linux-'+arch+'.tar.gz'),'w:gz') as archive:
                    entry=tarfile.TarInfo('release.json');entry.size=len(raw);archive.addfile(entry,io.BytesIO(raw))
            manifest.assemble(folder,'9.8.7','a'*40)
            installer=folder/'install.sh'
            subprocess.run(['bash','-n',str(installer)],check=True)
            for helper in ('maintenance','recovery'):
                observed=subprocess.run(['bash','-c','source "$1"; '+helper+'_source','bash',str(installer)],capture_output=True,check=True,text=True)
                self.assertEqual(observed.stdout,(ROOT/'installer'/(helper+'.py')).read_text())
            # No sibling helper is present: the downloaded installer is standalone.
            result=subprocess.run(['bash','-c','source "$1"; home_source','bash',str(installer)],capture_output=True,check=True,text=True)
            self.assertEqual(result.stdout.strip(),(ROOT/'installer/home.py').read_text().strip())
            # A downloaded release must retain its checksummed helper even if
            # an unrelated/stale helper is present in the download directory.
            (folder/'home.py').write_text('raise RuntimeError("adjacent-helper-selected")\n')
            result=subprocess.run(['bash','-c','source "$1"; home_source','bash',str(installer)],capture_output=True,check=True,text=True)
            self.assertEqual(result.stdout.strip(),(ROOT/'installer/home.py').read_text().strip())
            guide=(folder/'INSTALL.md').read_text()
            self.assertIn('--version v9.8.7 --profile home-http',guide)
            self.assertNotIn('/download/vMAJOR.MINOR.PATCH/',guide)

    def test_source_checkout_requires_its_helper_when_none_is_embedded(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);installer=folder/'install.sh'
            installer.write_text((ROOT/'installer/install.sh').read_text())
            result=subprocess.run(['bash','-c','source "$1"; home_source','bash',str(installer)],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Home network helper is unavailable',result.stderr)
            (folder/'home.py').write_text((ROOT/'installer/home.py').read_text())
            result=subprocess.run(['bash','-c','source "$1"; home_source','bash',str(installer)],capture_output=True,check=True,text=True)
            self.assertEqual(result.stdout.strip(),(ROOT/'installer/home.py').read_text().strip())

class PublisherOwnershipTests(unittest.TestCase):
    def test_conflicts_are_retried_and_only_tracked_removed_names_are_freed(self):
        from unittest.mock import MagicMock
        p=home.Publisher.__new__(home.Publisher)
        old=MagicMock();old.GetState.return_value=3
        unrelated=MagicMock();unrelated.GetState.return_value=2
        replacement=MagicMock();replacement.GetState.return_value=2
        p.groups={'conflict.local':old,'owned.local':unrelated};p.retry_after={}
        p.server=MagicMock();p.bus=MagicMock();p.dbus=MagicMock();p.dbus.Interface.return_value=replacement
        p.interface=2;p.address='192.168.10.5'
        result=p.reconcile({'conflict.local':{'applicationId':'one'},'owned.local':{'applicationId':'two'}})
        old.Free.assert_called_once();unrelated.Free.assert_not_called()
        self.assertEqual(result['conflict.local']['state'],'published')
        p.reconcile({'owned.local':{'applicationId':'two'}})
        replacement.Free.assert_called_once();unrelated.Free.assert_not_called()

class SetupRetryTests(unittest.TestCase):
    def test_partial_write_retry_reconciles_file_and_secret_without_extending_expiry(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory);kube=FakeKube();c=config()
            home.prepare(c,state,kube)
            original=(state/'setup.json').read_bytes()
            # A missing host file retains the original absolute expiry/token.
            (state/'setup.json').unlink();home.prepare(c,state,kube)
            self.assertEqual((state/'setup.json').read_bytes(),original)
            # Simulate root renewal writing its file before the API write failed.
            credential=json.loads(original);credential['token']='r'*43
            (state/'setup.json').write_text(json.dumps(credential))
            home.prepare(c,state,kube)
            saved=json.loads(base64.b64decode(kube.get('secret','platform-home-bootstrap')['data']['setup.json']))
            self.assertEqual(saved,credential)
