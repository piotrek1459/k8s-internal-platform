#!/usr/bin/env python3
"""Owned home-network configuration, PKI and Avahi reconciliation.

The installer invokes prepare/credentials as root. The long-lived agent runs as
kip-network with a scoped kubeconfig, no shell execution and no host-write API.
CA keys stay on the host. Kubernetes contains only the intended leaf key.
"""
import argparse
import base64
import datetime as dt
import grp
import hashlib
import http.client
import ssl
import urllib.request
import urllib.parse
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time

OWNER = 'k8s-internal-platform'
USER = 'kip-network'
PRIVATE = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
APP_ID = re.compile(r'app_[0-9a-f]{16}\Z')
INTERFACE = re.compile(r'[a-zA-Z0-9_.:-]{1,15}\Z')
DOMAIN = re.compile(r'kip-[0-9a-f]{12}\.local\Z')


def run(args, data=None, timeout=30):
    value = subprocess.run([str(x) for x in args], input=data, capture_output=True, timeout=timeout)
    if value.returncode:
        # External errors can contain private payloads. Publish only bounded codes.
        raise RuntimeError('host_command_failed:' + Path(str(args[0])).name)
    if len(value.stdout) > 4 * 1024 * 1024:
        raise ValueError('oversized_host_response')
    return value.stdout


def private(address):
    ip = ipaddress.ip_address(address)
    return ip.version == 4 and any(ip in prefix for prefix in PRIVATE)


def ranges(values, subnet):
    if not isinstance(values, list) or not 1 <= len(values) <= 16 or len(set(values)) != len(values):
        raise ValueError('source_ranges_require_1_to_16_unique_entries')
    for value in values:
        prefix = ipaddress.ip_network(value, strict=True)
        if prefix.version != 4 or not prefix.subnet_of(subnet):
            raise ValueError('source_range_outside_selected_lan')
    return values


def validate(config):
    if config.get('schemaVersion') != 1 or config.get('profile') not in ('home-http', 'home-https'):
        raise ValueError('invalid_home_profile')
    if not re.fullmatch(r'[0-9a-f]{12}', config['installationID']) or not INTERFACE.fullmatch(config['interface']):
        raise ValueError('invalid_installation_identity')
    prefix = ipaddress.ip_network(config['subnet'], strict=True)
    if not private(config['address']) or ipaddress.ip_address(config['address']) not in prefix or not any(prefix.subnet_of(p) for p in PRIVATE):
        raise ValueError('home_listener_requires_its_private_ipv4_subnet')
    if type(config['port']) is not int or not 1024 <= config['port'] <= 65535:
        raise ValueError('invalid_listener_port')
    expected_domain = 'kip-' + config['installationID'] + '.local'
    expected_host = config['address'] if config['profile'] == 'home-http' else 'platform-kip-' + config['installationID'] + '.local'
    if config['applicationDomain'] != expected_domain or config['managementHostname'] != expected_host:
        raise ValueError('invalid_home_names')
    if config['profile'] == 'home-https' and config['port'] == 8080:
        raise ValueError('https_port_conflicts_with_device_enrollment')
    if any(prefix.overlaps(ipaddress.ip_network(n)) for n in ('10.42.0.0/16', '10.43.0.0/16')):
        raise ValueError('lan_overlaps_managed_cluster_networks')
    ranges(config['managementCIDRs'], prefix)
    ranges(config['applicationCIDRs'], prefix)
    return config


def select_network(addresses, interface=None, address=None):
    if interface and not INTERFACE.fullmatch(interface):
        raise ValueError('invalid_interface')
    choices = []
    for item in addresses:
        name = item['ifname']
        if interface and interface != name:
            continue
        if not interface and (name.startswith(('lo', 'docker', 'cni', 'flannel', 'veth', 'br-', 'virbr', 'tun', 'tap', 'wg')) or item.get('linkinfo', {}).get('info_kind') in ('bridge', 'veth', 'wireguard', 'tun')):
            continue
        if item.get('operstate') not in ('UP', 'UNKNOWN'):
            continue
        for entry in item.get('addr_info', []):
            ip = entry.get('local', '')
            if entry.get('family') != 'inet' or entry.get('scope') != 'global' or not private(ip) or (address and address != ip):
                continue
            prefix = ipaddress.ip_network(ip + '/' + str(entry['prefixlen']), strict=False)
            if not any(prefix.subnet_of(p) for p in PRIVATE):
                continue
            choices.append({'interface': name, 'address': ip, 'subnet': str(prefix)})
    if len(choices) != 1:
        raise ValueError('select_one_private_lan_with_interface_and_bind_address')
    return choices[0]


def configuration(args):
    addresses = json.loads(run(['ip', '-j', '-4', 'address', 'show']))
    old = Path(args.state) / 'home.json'
    if old.exists():
        config = validate(json.loads(old.read_text()))
        selected = select_network(addresses, args.interface or config['interface'], args.address or config['address'])
        for field in selected:
            if config[field] != selected[field]:
                raise ValueError('installed_network_migration_is_not_supported')
        if args.profile != config['profile'] or (args.port and args.port != config['port']):
            raise ValueError('installed_profile_migration_is_not_supported')
        for key in ('management', 'application'):
            supplied = getattr(args, key + '_cidrs')
            if supplied and supplied.split(',') != config[key + 'CIDRs']:
                raise ValueError('use_network_settings_to_change_access_policy')
        return config
    selected = select_network(addresses, args.interface, args.address)
    installation_id = secrets.token_hex(6)
    config = {**selected, 'schemaVersion': 1, 'installationID': installation_id, 'profile': args.profile,
              'port': args.port or (8080 if args.profile == 'home-http' else 8443),
              'managementHostname': selected['address'] if args.profile == 'home-http' else 'platform-kip-' + installation_id + '.local',
              'applicationDomain': 'kip-' + installation_id + '.local',
              'managementCIDRs': args.management_cidrs.split(',') if args.management_cidrs else [selected['subnet']],
              'applicationCIDRs': args.application_cidrs.split(',') if args.application_cidrs else [selected['subnet']]}
    validate(config)
    for port in ([config['port'], 8080] if config['profile'] == 'home-https' else [config['port']]):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((config['address'], port))
    return config


def atomic(path, raw, mode=0o600):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        os.fchmod(file.fileno(), mode)
        file.write(raw)
        file.flush()
        os.fsync(file.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


NETWORKMANAGER_CNI_CONFIG = b'''# Managed by k8s-internal-platform: CNI interface ownership, schema 1.
[device-k8s-internal-platform-cni]
match-device=interface-name:cni0;interface-name:flannel.*;interface-name:veth*
managed=0
'''


def networkmanager(check_only=False, directory=Path('/etc/NetworkManager/conf.d')):
    try:
        status = subprocess.run(['systemctl', 'is-active', '--quiet', 'NetworkManager.service'],
                                capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError('networkmanager_status_failed') from None
    if status.returncode in (3, 4):
        return
    if status.returncode != 0:
        raise RuntimeError('networkmanager_status_failed')
    if not shutil.which('nmcli'):
        raise ValueError('networkmanager_requires_nmcli')
    path = Path(directory) / '90-k8s-internal-platform.conf'
    if path.is_symlink() or (path.exists() and (
            not path.is_file() or path.stat().st_uid != os.geteuid()
            or path.stat().st_mode & 0o022 or path.read_bytes() != NETWORKMANAGER_CNI_CONFIG)):
        raise ValueError('networkmanager_config_conflict')
    if check_only:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        atomic(path, NETWORKMANAGER_CNI_CONFIG, 0o644)
    # Reload on retry too: a previous invocation may have written the file but
    # failed before the running daemon loaded it. Physical profiles are unchanged.
    run(['nmcli', 'general', 'reload', 'conf'])


class Kube:
    def __init__(self, tool, kubeconfig):
        self.base = [tool, '--kubeconfig', kubeconfig, '--request-timeout=8s']

    def get(self, kind, name=None, namespace='platform-system'):
        return json.loads(run(self.base + ['-n', namespace, 'get', kind] + ([name] if name else []) + ['-o', 'json']))

    def find(self, kind, name):
        raw = run(self.base + ['-n', 'platform-system', 'get', kind, name, '--ignore-not-found', '-o', 'json'])
        return json.loads(raw) if raw.strip() else None

    def apply(self, value):
        return run(self.base + ['apply', '-f', '-'], json.dumps(value).encode())

    def replace(self, value):
        return run(self.base + ['replace', '-f', '-'], json.dumps(value).encode())


def metadata(name, config, namespace='platform-system'):
    return {'name': name, 'namespace': namespace, 'labels': {'app.kubernetes.io/part-of': OWNER, 'platform.local/installation-id': config['installationID']}}


def owned(obj, config):
    labels = obj.get('metadata', {}).get('labels', {})
    if labels.get('app.kubernetes.io/part-of') != OWNER or labels.get('platform.local/installation-id') != config['installationID'] or obj['metadata'].get('deletionTimestamp'):
        raise ValueError('installation_object_ownership_changed')


def secret(name, config, data, kind='Opaque'):
    return {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': metadata(name, config), 'type': kind,
            'data': {key: base64.b64encode(value).decode() for key, value in data.items()}}


def issue_leaf(config, ca_dir, runtime, names=()):
    folder = Path(runtime)
    extension = folder / 'leaf.ext'
    san = ','.join('DNS:' + name for name in sorted(set(names) | {config['managementHostname']})) + ',IP:' + config['address']
    atomic(extension, ('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=' + san + '\n').encode())
    key, csr, cert = (folder / name for name in ('leaf.key', 'leaf.csr', 'leaf.crt'))
    run(['openssl', 'req', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-subj', '/CN=' + config['managementHostname'], '-keyout', key, '-out', csr])
    run(['openssl', 'x509', '-req', '-in', csr, '-CA', Path(ca_dir) / 'ca.crt', '-CAkey', Path(ca_dir) / 'ca.key',
         '-set_serial', str(secrets.randbits(128) + 1), '-out', cert, '-days', '90', '-sha256', '-extfile', extension])
    result = {'tls.crt': cert.read_bytes(), 'tls.key': key.read_bytes()}
    for path in (extension, key, csr, cert):
        path.unlink(missing_ok=True)
    return result


def prepare(config, state, kube, renew_setup=False):
    state = Path(state)
    old = state / 'home.json'
    if old.exists() and json.loads(old.read_text()) != config:
        raise ValueError('installed_configuration_differs')
    atomic(old, (json.dumps(config, indent=2) + '\n').encode())
    setup = state / 'setup.json'
    existing_setup = kube.find('secret', 'platform-home-bootstrap')
    if existing_setup:
        owned(existing_setup, config)
        if existing_setup.get('type') != 'Opaque':
            raise ValueError('existing_setup_type_differs')
    if not setup.exists() and existing_setup and not renew_setup:
        # Recover an interrupted/lost host file without extending its expiry.
        retained = base64.b64decode(existing_setup['data']['setup.json'], validate=True)
        credential = json.loads(retained)
        if len(credential['token']) < 32 or dt.datetime.fromisoformat(credential['expiresAt']).tzinfo is None:
            raise ValueError('invalid_retained_setup_credential')
        atomic(setup, retained)
    if not setup.exists() or renew_setup:
        issued = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
        atomic(setup, json.dumps({'token': secrets.token_urlsafe(32), 'expiresAt': issued.isoformat()}).encode())
    expected = base64.b64encode(setup.read_bytes()).decode()
    if not existing_setup or existing_setup.get('data', {}).get('setup.json') != expected:
        # A previous root-file write may have succeeded before an API outage.
        kube.apply(secret('platform-home-bootstrap', config, {'setup.json': setup.read_bytes()}))
    if config['profile'] == 'home-https':
        ca = state / 'pki'
        ca.mkdir(mode=0o700, exist_ok=True)
        existing = kube.find('secret', 'platform-private-tls')
        if existing:
            owned(existing, config)
            if existing.get('type') != 'kubernetes.io/tls':
                raise ValueError('existing_certificate_type_differs')
        if not (ca / 'ca.key').exists():
            if existing:
                raise ValueError('existing_certificate_requires_its_original_ca')
            if (ca / 'ca.crt').exists():
                raise ValueError('incomplete_ca_identity')
            run(['openssl', 'req', '-x509', '-newkey', 'rsa:3072', '-nodes', '-sha256', '-days', '3650', '-subj', '/CN=Platform ' + config['installationID'] + ' CA',
                 '-keyout', ca / 'ca.key', '-out', ca / 'ca.crt', '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign,cRLSign'])
        # Do not rotate leaf or CA identity during ordinary reruns.
        if not existing:
            with tempfile.TemporaryDirectory() as runtime:
                kube.apply(secret('platform-private-tls', config, issue_leaf(config, ca, runtime), 'kubernetes.io/tls'))


def values(config, state, kube):
    # Kube-proxy may SNAT host-network -> ClusterIP traffic to the node's CNI
    # bridge. Trust only that reserved host address, never the Pod CIDR.
    # Kubelet Ready can precede allocation of the PodCIDR on a fresh
    # native node. Wait only for that missing field; reject invalid topology or
    # an assigned unexpected network immediately.
    deadline = time.monotonic() + 30
    while True:
        nodes = kube.get('node')['items']
        if len(nodes) != 1:
            raise ValueError('home_requires_one_managed_node')
        cidr = nodes[0].get('spec', {}).get('podCIDR')
        if cidr:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError('managed_pod_network_not_ready')
        time.sleep(1)
    pod_network = ipaddress.ip_network(cidr)
    if pod_network.version != 4 or not pod_network.subnet_of(ipaddress.ip_network('10.42.0.0/16')) or pod_network.num_addresses < 4:
        raise ValueError('unexpected_managed_pod_network')
    proxy = str(pod_network.network_address + 1)
    ca = Path(state) / 'pki' / 'ca.crt'
    return {'home': {'enabled': True, **config, 'caCertificate': ca.read_text() if config['profile'] == 'home-https' else '',
             'gatewaySourceAddress': proxy,
             'setupRevision': hashlib.sha256((Path(state) / 'setup.json').read_bytes()).hexdigest(),
             'gatewayConfiguration': json.dumps(dynamic(config, config))}}


def dynamic(config, policy, version='initial', certificate='', attempt=0):
    prefix = ipaddress.ip_network(config['subnet'])
    management = ranges(policy['managementCIDRs'], prefix)
    applications = ranges(policy['applicationCIDRs'], prefix)
    # Management routing is file-owned (Kubernetes Ingress does not permit IP hosts).
    data = {'http': {'middlewares': {
        'configuration-stamp': {'headers': {'customResponseHeaders': {'X-Platform-Network-Revision': str(version), 'X-Platform-Certificate-Revision': certificate, 'X-Platform-Configuration-Attempt': str(attempt)}}},
        'private-source': {'ipAllowList': {'sourceRange': [config['subnet']]}},
        'management-source': {'ipAllowList': {'sourceRange': management}},
        'enrollment-source': {'ipAllowList': {'sourceRange': list(dict.fromkeys(management + applications))}},
        'application-source': {'ipAllowList': {'sourceRange': applications}}},
        'routers': {'management': {'entryPoints': ['private'], 'rule': 'Host(`' + config['managementHostname'] + '`)',
                                   'middlewares': ['management-source'], 'service': 'management'}},
        'services': {'management': {'loadBalancer': {'servers': [{'url': 'http://platform.platform-system.svc.cluster.local:80'}]}}}}}
    if config['profile'] == 'home-https':
        data['tls'] = {'certificates': [{'certFile': '/certificates/tls.crt', 'keyFile': '/certificates/tls.key'}],
                       'options': {'default': {'minVersion': 'VersionTLS12', 'sniStrict': True}}}
        public_paths = 'Path(`/connect`) || Path(`/api/v1/connection`) || Path(`/ca.crt`) || PathPrefix(`/_app/`) || Path(`/favicon.png`)'
        data['http']['routers']['enrollment'] = {'entryPoints': ['enrollment'], 'rule': 'Host(`' + config['address'] + '`) && (' + public_paths + ')',
                                                'middlewares': ['enrollment-source'], 'service': 'management'}
        data['http']['routers']['connection'] = {'entryPoints': ['private'], 'rule': 'Host(`' + config['managementHostname'] + '`) && (Path(`/api/v1/connection`) || Path(`/ca.crt`))',
                                                'middlewares': ['enrollment-source'], 'service': 'management'}
    return data


def route_names(config, ingresses, services, deployments):
    service_map = {s['metadata']['name']: s for s in services}
    deployment_map = {d['metadata']['name']: d for d in deployments}
    result = {}
    for route in ingresses:
        meta = route['metadata']; labels = meta.get('labels', {}); app = labels.get('platform.local/app-id', '')
        if route.get('spec', {}).get('ingressClassName') != 'platform-home':
            continue
        name = meta['name']
        if not APP_ID.fullmatch(app) or name != 'app-' + app.replace('_', '-') or labels.get('app.kubernetes.io/part-of') != OWNER :
            raise ValueError('home_route_ownership_invalid')
        if meta.get('deletionTimestamp'):
            continue
        related_resources = (service_map.get(name), deployment_map.get(name))
        # Creation/deletion spans several API objects; incomplete owned intent
        # does not withdraw unrelated established names or management discovery.
        if any(not obj or obj['metadata'].get('deletionTimestamp') for obj in related_resources):
            continue
        for related in related_resources:
            if related['metadata'].get('labels', {}).get('platform.local/app-id') != app or related['metadata'].get('labels', {}).get('app.kubernetes.io/part-of') != OWNER:
                raise ValueError('home_route_resources_not_owned')
        service = service_map[name]
        deployment = deployment_map[name]
        selector = service.get('spec', {}).get('selector', {})
        if service.get('spec', {}).get('type', 'ClusterIP') != 'ClusterIP' or selector.get('platform.local/app-id') != app or selector != deployment.get('spec', {}).get('selector', {}).get('matchLabels'):
            raise ValueError('home_route_selector_invalid')
        for resource in (route, service, deployment):
            helm = resource['metadata'].get('annotations', {})
            if helm.get('meta.helm.sh/release-name') != name or helm.get('meta.helm.sh/release-namespace') != 'platform-apps':
                raise ValueError('home_route_release_ownership_invalid')
        annotations = meta.get('annotations', {})
        if annotations.get('traefik.ingress.kubernetes.io/router.entrypoints') != 'private' or annotations.get('traefik.ingress.kubernetes.io/router.middlewares') != 'application-source@file':
            raise ValueError('home_route_policy_invalid')
        rules = route['spec'].get('rules', [])
        if len(rules) != 1:
            raise ValueError('home_route_rules_invalid')
        host = rules[0].get('host', '')
        suffix = '-' + config['applicationDomain']
        label = host[:-len(suffix)] if host.endswith(suffix) else ''
        if not re.fullmatch(r'app-[a-z0-9](?:[a-z0-9-]*[a-z0-9])?', label) or len(host.removesuffix('.local')) > 63:
            raise ValueError('home_route_name_invalid')
        paths = rules[0].get('http', {}).get('paths', [])
        if len(paths) != 1 or paths[0].get('path') != '/' or paths[0].get('backend', {}).get('service') != {'name': name, 'port': {'name': 'http'}}:
            raise ValueError('home_route_backend_invalid')
        if host in result:
            raise ValueError('home_route_name_collision')
        result[host] = {'applicationId': app, 'ingressUID': meta['uid']}
    if len(result) > 256:
        raise ValueError('home_discovery_capacity_exceeded')
    if config['profile'] == 'home-https':
        result[config['managementHostname']] = {'applicationId': '', 'ingressUID': ''}
    return result


class Publisher:
    def __init__(self, interface, address):
        import dbus
        self.bus = dbus.SystemBus()
        self.dbus = dbus
        self.server = dbus.Interface(self.bus.get_object('org.freedesktop.Avahi', '/'), 'org.freedesktop.Avahi.Server')
        self.interface = socket.if_nametoindex(interface)
        self.address = address
        self.groups = {}
        self.retry_after = {}

    def reconcile(self, names):
        for old in list(self.groups):
            if old not in names:
                self.groups.pop(old).Free()
                self.retry_after.pop(old, None)
        result = {}
        for name, identity in names.items():
            if name in self.groups and int(self.groups[name].GetState()) in (3, 4) and time.monotonic() >= self.retry_after.get(name, 0):
                self.groups.pop(name).Free()
                self.retry_after[name] = time.monotonic() + 15
            if name not in self.groups:
                path = self.server.EntryGroupNew()
                group = self.dbus.Interface(self.bus.get_object('org.freedesktop.Avahi', path), 'org.freedesktop.Avahi.EntryGroup')
                try:
                    group.AddAddress(self.interface, 0, 16, name, self.address)  # IPv4, no reverse record.
                    group.Commit()
                    self.groups[name] = group
                except Exception as error:
                    group.Free()
                    if getattr(error, 'get_dbus_name', lambda: '')() == 'org.freedesktop.Avahi.CollisionError':
                        result[name] = {**identity, 'state': 'conflict'}
                        continue
                    raise
            state = int(self.groups[name].GetState())
            result[name] = {**identity, 'state': 'published' if state == 2 else 'conflict' if state in (3, 4) else 'pending'}
        return result

    def close(self):
        for group in self.groups.values():
            try:
                group.Free()
            except Exception:
                pass
        self.groups.clear()
        self.retry_after.clear()


def update_data(kube, name, config, data):
    obj = kube.get('configmap', name)
    owned(obj, config)
    if obj.get('data') != data:
        obj['data'] = data
        kube.replace(obj)


def renew(config, state, runtime, kube, names):
    if config['profile'] != 'home-https':
        return None
    obj = kube.get('secret', 'platform-private-tls')
    owned(obj, config)
    cert = base64.b64decode(obj['data']['tls.crt'], validate=True)
    path = Path(runtime) / 'current.crt'
    atomic(path, cert)
    try:
        # A near-expiry leaf is renewed from the same host CA; never rotate trust.
        check = subprocess.run(['openssl', 'x509', '-in', str(path), '-noout', '-checkend', str(14 * 86400)], capture_output=True)
        san = run(['openssl', 'x509', '-in', path, '-noout', '-ext', 'subjectAltName']).decode()
        actual_names = set(re.findall(r'DNS:([^,\s]+)', san))
        expected_names = set(names) | {config['managementHostname']}
        if check.returncode or actual_names != expected_names:
            run(['openssl', 'x509', '-in', Path(state) / 'pki' / 'ca.crt', '-noout', '-checkend', str(30 * 86400)])
            leaf = issue_leaf(config, Path(state) / 'pki', runtime, expected_names)
            obj['data'] = {key: base64.b64encode(raw).decode() for key, raw in leaf.items()}
            kube.replace(obj)
            cert = leaf['tls.crt'];atomic(path, cert)
        expiry = run(['openssl', 'x509', '-in', path, '-noout', '-enddate']).decode().strip().split('=', 1)[1]
        der = run(['openssl', 'x509', '-in', path, '-outform', 'DER'])
        return {'expiresAt': expiry, 'fingerprint': hashlib.sha256(der).hexdigest()}
    finally:
        path.unlink(missing_ok=True)


class RESTKube:
    """Low-overhead scoped agent transport; no kubectl forks or proxy environment."""
    def __init__(self, path):
        config = json.loads(Path(path).read_text())
        cluster = config['clusters'][0]['cluster']
        server = urllib.parse.urlsplit(cluster['server'])
        if server.scheme != 'https' or server.username or server.password or server.path not in ('', '/'):
            raise ValueError('invalid_agent_api_endpoint')
        self.server = cluster['server'].rstrip('/')
        context = ssl.create_default_context(cadata=base64.b64decode(cluster['certificate-authority-data']).decode())
        self.transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
        self.token = config['users'][0]['user']['token']

    def request(self, method, path, body=None):
        req = urllib.request.Request(self.server + path, data=json.dumps(body).encode() if body is not None else None,
            method=method, headers={'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'})
        try:
            with self.transport.open(req, timeout=8) as response:
                raw = response.read(4 * 1024 * 1024 + 1)
            if len(raw) > 4 * 1024 * 1024:
                raise ValueError('oversized_agent_api_response')
            return json.loads(raw)
        except (OSError, ValueError) as error:
            raise RuntimeError('cluster_api_unavailable') from error

    def resource(self, kind, namespace, name=None):
        mapping = {'configmap': ('/api/v1', 'configmaps'), 'secret': ('/api/v1', 'secrets'),
                   'service': ('/api/v1', 'services'), 'deployment': ('/apis/apps/v1', 'deployments'),
                   'ingress': ('/apis/networking.k8s.io/v1', 'ingresses')}
        group, plural = mapping[kind]
        if not re.fullmatch(r'[a-z0-9-]+', namespace) or (name and not re.fullmatch(r'[a-z0-9-]+', name)):
            raise ValueError('invalid_agent_resource')
        return group + '/namespaces/' + namespace + '/' + plural + ('/' + name if name else '?limit=512')

    def get(self, kind, name=None, namespace='platform-system'):
        result = self.request('GET', self.resource(kind, namespace, name))
        if not name and result.get('metadata', {}).get('continue'):
            raise ValueError('agent_resource_capacity_exceeded')
        return result

    def replace(self, obj):
        kind = {'ConfigMap': 'configmap', 'Secret': 'secret'}[obj['kind']]
        return self.request('PUT', self.resource(kind, obj['metadata']['namespace'], obj['metadata']['name']), obj)


def gateway_ack(config, state, version, certificate):
    """Verify live file-provider generation and, for TLS, the actual peer leaf."""
    context = ssl.create_default_context(cafile=str(Path(state) / 'pki' / 'ca.crt')) if config['profile'] == 'home-https' else None
    raw = socket.create_connection((config['address'], config['port']), timeout=3)
    if context:
        try:
            raw = context.wrap_socket(raw, server_hostname=config['managementHostname'])
            if hashlib.sha256(raw.getpeercert(binary_form=True)).hexdigest() != certificate:
                raw.close()
                return False
        except Exception:
            raw.close()
            raise
    connection = http.client.HTTPConnection(config['managementHostname'], config['port'], timeout=3)
    connection.sock = raw
    try:
        connection.request('GET', '/readyz')
        response = connection.getresponse()
        response.read(65536)
        return response.status in (200, 403) and response.getheader('X-Platform-Network-Revision') == str(version) and (not certificate or response.getheader('X-Platform-Certificate-Revision') == certificate)
    finally:
        connection.close()


def agent(config, state, runtime, kube):
    publisher = None
    attempt, retry_after = 0, 0
    while True:
        status = {'observedAt': dt.datetime.now(dt.timezone.utc).isoformat(), 'state': 'pending', 'names': {}, 'appliedVersion': ''}
        try:
            policy_obj = kube.get('configmap', 'platform-home-access');owned(policy_obj, config)
            policy = json.loads(policy_obj['data']['policy.json'])
            version = policy_obj['metadata']['resourceVersion']
            desired = route_names(config, kube.get('ingress', namespace='platform-apps')['items'], kube.get('service', namespace='platform-apps')['items'], kube.get('deployment', namespace='platform-apps')['items'])
            cert = renew(config, state, runtime, kube, desired)
            fingerprint = cert['fingerprint'] if cert else ''
            if cert:
                status['certificate'] = cert
            update_data(kube, 'platform-private', config, {'dynamic.yaml': json.dumps(dynamic(config, policy, version, fingerprint, attempt))})
            try:
                acknowledged = gateway_ack(config, state, version, fingerprint)
            except OSError:
                acknowledged = False
            if acknowledged:
                status['appliedVersion'] = version
                retry_after = time.monotonic() + 30
            elif time.monotonic() >= retry_after:
                attempt += 1
                retry_after = time.monotonic() + 30
            if publisher is None:
                publisher = Publisher(config['interface'], config['address'])
            status['names'] = publisher.reconcile(desired)
            status['state'] = 'ready' if acknowledged and all(n['state'] == 'published' for n in status['names'].values()) else 'pending'
        except Exception as error:
            status['state'] = 'degraded'
            status['error'] = str(error) if isinstance(error, (ValueError, RuntimeError)) and re.fullmatch(r'[a-z_]+(?::[a-z0-9_-]+)?', str(error)) else 'host_integration_unavailable'
            # Keep established names during a control-plane outage. Invalid intent
            # or a lost Avahi connection is withdrawn and re-evaluated instead.
            if not isinstance(error, RuntimeError):
                if publisher:
                    publisher.close()
                publisher = None
        try:
            update_data(kube, 'platform-home-status', config, {'status.json': json.dumps(status, sort_keys=True)})
        except Exception:
            pass
        time.sleep(3)


def credentials(config, state, kube):
    # Dedicated legacy SA token is confined to this bounded host agent's RBAC.
    # The host service cannot read the administrator kubeconfig.
    token = None
    for _ in range(60):
        obj = kube.get('secret', 'platform-home-agent-token')
        owned(obj, config)
        if obj.get('data', {}).get('token'):
            token = base64.b64decode(obj['data']['token']).decode()
            break
        time.sleep(1)
    if not token:
        raise RuntimeError('agent_credential_not_ready')
    admin = json.loads(run(kube.base + ['config', 'view', '--raw', '--minify', '-o', 'json']))
    cluster = admin['clusters'][0]['cluster']
    raw = {'apiVersion': 'v1', 'kind': 'Config', 'clusters': [{'name': 'local', 'cluster': cluster}],
           'users': [{'name': 'agent', 'user': {'token': token}}],
           'contexts': [{'name': 'agent', 'context': {'cluster': 'local', 'user': 'agent'}}], 'current-context': 'agent'}
    atomic(Path(state) / 'network-agent.kubeconfig', json.dumps(raw).encode())
    gid = grp.getgrnam(USER).gr_gid
    os.chown(state, 0, gid);os.chmod(state, 0o750)
    for name in ('home.json', 'network-agent.kubeconfig', 'pki', 'pki/ca.key', 'pki/ca.crt'):
        path = Path(state) / name
        if path.exists():
            os.chown(path, 0, gid);os.chmod(path, 0o750 if path.is_dir() else 0o640)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('configure', 'prepare', 'values', 'credentials', 'agent',
                                          'host-network-check', 'host-network-prepare'))
    parser.add_argument('--profile', choices=('home-http', 'home-https'))
    parser.add_argument('--interface');parser.add_argument('--address');parser.add_argument('--port', type=int)
    parser.add_argument('--management-cidrs');parser.add_argument('--application-cidrs')
    parser.add_argument('--state', default='/etc/k8s-internal-platform')
    parser.add_argument('--tools', default='/usr/local/lib/k8s-internal-platform')
    parser.add_argument('--kubeconfig', default='/etc/rancher/k3s/k3s.yaml')
    parser.add_argument('--runtime', default='/run/kip-network')
    parser.add_argument('--config');parser.add_argument('--renew-setup', action='store_true')
    args = parser.parse_args()
    if args.command in ('host-network-check', 'host-network-prepare'):
        networkmanager(check_only=args.command == 'host-network-check');return
    if args.command == 'configure':
        print(json.dumps(configuration(args), sort_keys=True));return
    path = Path(args.config) if args.config else Path(args.state) / 'home.json'
    config = validate(json.loads(path.read_text()))
    kube = Kube(str(Path(args.tools) / 'kubectl'), args.kubeconfig)
    if args.command == 'prepare':prepare(config, args.state, kube, args.renew_setup)
    if args.command == 'values':print(json.dumps(values(config, args.state, kube)))
    if args.command == 'credentials':credentials(config, args.state, kube)
    if args.command == 'agent':agent(config, args.state, args.runtime, RESTKube(args.kubeconfig))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Never echo Kubernetes/openssl output, certificate keys or auth material.
        code = str(error) if isinstance(error, (ValueError, RuntimeError)) and re.fullmatch(r'[a-z_]+(?::[a-z0-9_-]+)?', str(error)) else 'home_network_operation_failed'
        raise SystemExit(code)
