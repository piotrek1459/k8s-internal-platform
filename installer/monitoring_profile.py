"""Fixed single-node monitoring resources. No Helm release or host mounts."""
import base64
import hashlib
import json

import monitoring as profile

NS = profile.NAMESPACE
# Multi-platform index digests (linux/amd64 and linux/arm64).
IMAGES = {
    # Prometheus v3.17.0, Loki 3.7.11, Grafana 13.4.0, Alloy v1.23.0.
    'prometheus': 'docker.io/prom/prometheus@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c',
    'loki': 'docker.io/grafana/loki@sha256:4c86f2ad5003304c8da84d29da2279b04eb999d716f8089c88e4fa4a44b0781e',
    'grafana': 'docker.io/grafana/grafana@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2',
    'alloy': 'docker.io/grafana/alloy@sha256:b209f37fad4426ba7ce4bc9911a5b4db3d369502543558845c7d3699fd48fb74',
}
PORTS = {'prometheus': 9090, 'loki': 3100, 'alloy': 3500}
USERS = {'prometheus': 65534, 'loki': 10001, 'grafana': 472, 'alloy': 473}
MEMORY_MIB = {'prometheus': 384, 'loki': 384, 'grafana': 384, 'alloy': 192}

PROMETHEUS = """global:
  scrape_interval: 15s
  scrape_timeout: 6s
  evaluation_interval: 15s
rule_files: [/etc/kip/rules.yml]
scrape_configs:
  - job_name: kip
    metrics_path: /internal/metrics
    follow_redirects: false
    sample_limit: 300
    authorization:
      credentials_file: /etc/kip-secret/token
    static_configs:
      - targets: [platform.platform-system.svc:80]
"""

RULES = """groups:
  - name: platform
    rules:
      - alert: RepeatedDeploymentFailures
        expr: sum(increase(kip_operation_duration_seconds_count{outcome="failed",action=~"create|update|rollback|reapply"}[15m])) >= 2
        for: 30s
        labels: {severity: warning}
        annotations:
          summary: Repeated deployment failures. Inspect application operation history.
      - alert: SustainedResourcePressure
        expr: (kip_host_memory_available_bytes / kip_host_memory_capacity_bytes < 0.1) or (kip_storage_available_bytes / kip_storage_capacity_bytes < 0.15)
        for: 5m
        labels: {severity: warning}
        annotations:
          summary: Low available memory or storage. Check host and volume capacity.
      - alert: PlatformScrapeDown
        expr: up{job="kip"} == 0
        for: 2m
        labels: {severity: warning}
        annotations:
          summary: Platform metrics unavailable. Check the broker and collector access.
"""

LOKI = """auth_enabled: false
analytics:
  reporting_enabled: false
server:
  http_listen_port: 3100
  grpc_listen_address: 127.0.0.1
common:
  instance_addr: 127.0.0.1
  path_prefix: /data
  replication_factor: 1
  ring:
    kvstore: {store: inmemory}
  storage:
    filesystem:
      chunks_directory: /data/chunks
      rules_directory: /data/rules
schema_config:
  configs:
    - from: "2024-01-01"
      store: tsdb
      object_store: filesystem
      schema: v13
      index: {prefix: index_, period: 24h}
ingester:
  wal:
    dir: /data/wal
  chunk_idle_period: 5m
  max_chunk_age: 1h
limits_config:
  retention_period: 24h
  max_query_lookback: 24h
  reject_old_samples: true
  reject_old_samples_max_age: 24h
  ingestion_rate_mb: 1
  ingestion_burst_size_mb: 1
  max_line_size: 256
  max_global_streams_per_user: 8
  max_entries_limit_per_query: 1000
compactor:
  working_directory: /data/compactor
  retention_enabled: true
  delete_request_store: filesystem
  retention_delete_delay: 30m
  retention_delete_worker_count: 2
  compaction_interval: 10m
"""

ALLOY = r'''loki.source.api "operations" {
  http {
    listen_address = "0.0.0.0"
    listen_port = 3500
  }
  forward_to = [loki.relabel.allowlist.receiver]
}

loki.relabel "allowlist" {
  forward_to = [loki.process.operations.receiver]
  rule {
    source_labels = ["job"]
    regex = "kip-operations"
    action = "keep"
  }
  rule {
    regex = "job"
    action = "labelkeep"
  }
}

loki.process "operations" {
  forward_to = [loki.write.local.receiver]
  stage.match {
    selector = "{job=\"kip-operations\"} !~ \"^operation action=(create|update|restart|reapply|rollback|delete) outcome=(succeeded|failed)$\""
    action = "drop"
  }
}

loki.write "local" {
  endpoint {
    url = "http://loki:3100/loki/api/v1/push"
  }
}
'''

GRAFANA = {
    'SERVER_HTTP_ADDR': '127.0.0.1', 'SECURITY_ADMIN_USER': 'admin',
    'SECURITY_ADMIN_PASSWORD__FILE': '/etc/kip-secret/password',
    'AUTH_ANONYMOUS_ENABLED': 'false', 'USERS_ALLOW_SIGN_UP': 'false',
    'ANALYTICS_REPORTING_ENABLED': 'false', 'ANALYTICS_CHECK_FOR_UPDATES': 'false',
    'ANALYTICS_CHECK_FOR_PLUGIN_UPDATES': 'false', 'PLUGINS_PREINSTALL_DISABLED': 'true',
    'PATHS_PROVISIONING': '/etc/kip', 'DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH': '/etc/kip/boards/platform.json',
}

ARGS = {
    'prometheus': ['--config.file=/etc/kip/prometheus.yml', '--storage.tsdb.path=/data',
                   '--storage.tsdb.retention.time=24h', '--storage.tsdb.retention.size=512MB'],
    'loki': ['-config.file=/etc/kip/loki.yml'],
    'alloy': ['run', '--storage.path=/data', '--disable-reporting', '/etc/kip/config.alloy'],
}


def dashboard():
    panels = []
    def add(title, expr, unit='short', legend='', logs=False, *, maximum=None):
        source = {'type': 'loki', 'uid': 'kip-logs'} if logs else {'type': 'prometheus', 'uid': 'kip-metrics'}
        n = len(panels)
        series = [(expr, legend)] if isinstance(expr, str) else expr
        defaults = {'unit': unit}
        if not logs:
            defaults.update(min=0, custom={'axisSoftMax': 1} if unit == 'short' else {})
        if maximum is not None:
            defaults['max'] = maximum
        panels.append({'id': n+1, 'title': title, 'type': 'logs' if logs else 'timeseries',
                       'gridPos': {'x': 12*(n % 2), 'y': 8*(n//2), 'w': 12, 'h': 8},
                       'datasource': source, 'fieldConfig': {'defaults': defaults, 'overrides': []},
                       'targets': [{'refId': chr(65+i), 'expr': query, 'legendFormat': label, 'datasource': source}
                                   for i, (query, label) in enumerate(series)]})
    add('Deployment outcomes · 15 min', 'sum by (outcome) (increase(kip_operation_duration_seconds_count[15m]))',
        legend='{{outcome}}')
    add('Operation duration · p95', 'histogram_quantile(0.95, sum by (le) (rate(kip_operation_duration_seconds_bucket[15m])))',
        's', '95th percentile · 15 min')
    add('API errors · 5 min', 'sum by (class) (increase(kip_api_request_duration_seconds_count{class=~"4xx|5xx"}[5m]))',
        legend='{{class}}')
    add('API latency · p95', 'histogram_quantile(0.95, sum by (le) (rate(kip_api_request_duration_seconds_bucket[5m])))',
        's', '95th percentile · 5 min')
    add('Ready and desired replicas', [('kip_application_ready_replicas', 'Ready'),
                                       ('kip_application_desired_replicas', 'Desired')])
    add('Restarts on current Pods', 'kip_application_pod_restarts', legend='Restarts')
    add('Host CPU busy', 'rate(kip_host_cpu_busy_ticks_total[5m]) / rate(kip_host_cpu_ticks_total[5m])',
        'percentunit', 'Busy · 5 min', maximum=1)
    add('Host memory used', '1 - kip_host_memory_available_bytes / kip_host_memory_capacity_bytes',
        'percentunit', 'Used', maximum=1)
    add('Free space on the metadata filesystem', 'kip_storage_available_bytes', 'bytes', 'Available')
    add('Scrape health', 'up{job="kip"}', legend='1 healthy · 0 failed', maximum=1)
    add('Pending and firing alerts', 'ALERTS', legend='{{alertname}} · {{alertstate}}', maximum=1)
    add('Operation summaries', '{job="kip-operations"}', logs=True)
    return json.dumps({'title': 'Platform operations', 'uid': 'kip-operations', 'schemaVersion': 39,
                       'editable': False, 'refresh': '30s', 'time': {'from': 'now-1h', 'to': 'now'},
                       'panels': panels}, ensure_ascii=False)


def configs(digest):
    sources = [{'name': name, 'uid': uid, 'type': name.lower(), 'url': 'http://'+name.lower()+':'+str(port),
                'access': 'proxy', 'isDefault': name == 'Prometheus', 'editable': False}
               for name, uid, port in [('Prometheus', 'kip-metrics', 9090), ('Loki', 'kip-logs', 3100)]]
    provider = {'name': 'Platform', 'type': 'file', 'disableDeletion': True, 'allowUiUpdates': False,
                'options': {'path': '/etc/kip/boards'}}
    return {'prometheus': {'prometheus.yml': PROMETHEUS, 'rules.yml': RULES, 'scrape.sha256': digest},
            'grafana': {'sources.yaml': json.dumps({'apiVersion': 1, 'datasources': sources}),
                        'provider.yaml': json.dumps({'apiVersion': 1, 'providers': [provider]}),
                        'platform.json': dashboard()},
            'loki': {'loki.yml': LOKI}, 'alloy': {'config.alloy': ALLOY}}


# Both ends of every permitted flow are selected by namespace and Pod labels.
def policy(name):
    def peer(component):
        if component == 'broker':
            namespace, labels = 'platform-system', {'app.kubernetes.io/name': 'platform',
                                                     'app.kubernetes.io/instance': 'platform'}
        elif component == 'dns':
            namespace, labels = 'kube-system', {'k8s-app': 'kube-dns'}
        else:
            namespace, labels = NS, {'app': component}
        return {'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': namespace}},
                'podSelector': {'matchLabels': labels}}

    ingress, egress = [], []
    for src, dst, port in [('grafana', 'prometheus', 9090), ('grafana', 'loki', 3100),
                           ('broker', 'alloy', 3500), ('alloy', 'loki', 3100), ('prometheus', 'broker', 8080)]:
        ports = [{'port': port, 'protocol': 'TCP'}]
        if dst == name:
            ingress.append({'from': [peer(src)], 'ports': ports})
        if src == name:
            egress.append({'to': [peer(dst)], 'ports': ports})
    if egress:
        egress.append({'to': [peer('dns')], 'ports': [{'protocol': p, 'port': 53} for p in ('UDP', 'TCP')]})
    return {'podSelector': {'matchLabels': {'app': name}}, 'policyTypes': ['Ingress', 'Egress'],
            'ingress': ingress, 'egress': egress}


def deployment(name, labels):
    user = USERS[name]
    data = ({'persistentVolumeClaim': {'claimName': name+'-data'}} if name+'-data' in profile.CLAIMS
            else {'emptyDir': {'sizeLimit': '128Mi'}})
    config = {'name': name}
    if name == 'grafana':
        config['items'] = [{'key': key, 'path': folder+'/'+key} for key, folder in
                           [('provider.yaml', 'dashboards'), ('sources.yaml', 'datasources'), ('platform.json', 'boards')]]
    volumes = [{'name': 'config', 'configMap': config}, {'name': 'data', **data},
               {'name': 'tmp', 'emptyDir': {'sizeLimit': '32Mi'}}]
    mounts = [{'name': 'config', 'mountPath': '/etc/kip', 'readOnly': True},
              {'name': 'data', 'mountPath': '/var/lib/grafana' if name == 'grafana' else '/data'},
              {'name': 'tmp', 'mountPath': '/tmp'}]
    if name in ('prometheus', 'grafana'):
        volumes.append({'name': 'credential', 'secret': {'secretName': name, 'defaultMode': 0o440}})
        mounts.append({'name': 'credential', 'mountPath': '/etc/kip-secret', 'readOnly': True})
    probe = {'periodSeconds': 5, 'timeoutSeconds': 3, 'failureThreshold': 6}
    container = {'name': name, 'image': IMAGES[name], 'imagePullPolicy': 'IfNotPresent',
                 'resources': {'requests': {'cpu': '50m', 'memory': '96Mi'},
                               'limits': {'cpu': '500m', 'memory': str(MEMORY_MIB[name])+'Mi',
                                          'ephemeral-storage': '256Mi'}},
                 'securityContext': {'allowPrivilegeEscalation': False, 'readOnlyRootFilesystem': True,
                                     'capabilities': {'drop': ['ALL']}},
                 'volumeMounts': mounts, 'readinessProbe': probe}
    if name == 'grafana':
        container['env'] = [{'name': 'GF_'+k, 'value': v} for k, v in GRAFANA.items()]
        probe['exec'] = {'command': ['wget', '-q', '-O', '/dev/null', 'http://127.0.0.1:3000/api/health']}
    else:
        container['args'] = ARGS[name]
        if name == 'alloy':
            probe['tcpSocket'] = {'port': 3500}
        else:
            probe['httpGet'] = {'path': '/-/ready' if name == 'prometheus' else '/ready', 'port': PORTS[name]}
    pod = {'automountServiceAccountToken': False, 'enableServiceLinks': False, 'containers': [container],
           'securityContext': {'runAsNonRoot': True, 'runAsUser': user, 'runAsGroup': user, 'fsGroup': user,
                               'seccompProfile': {'type': 'RuntimeDefault'}}, 'volumes': volumes}
    return {'replicas': 1, 'strategy': {'type': 'Recreate'}, 'revisionHistoryLimit': 1,
            'selector': {'matchLabels': {'app': name}},
            'template': {'metadata': {'labels': {**labels, 'app': name}}, 'spec': pod}}


def resources(installation, token, password):
    """Policies precede writers. Credentials are only present in the two Secrets."""
    labels = {profile.LABEL: installation}
    rbac = 'rbac.authorization.k8s.io'
    def obj(kind, name, **data):
        version = {'Role': rbac+'/v1', 'RoleBinding': rbac+'/v1', 'Deployment': 'apps/v1',
                   'NetworkPolicy': 'networking.k8s.io/v1'}.get(kind, 'v1')
        meta = {'name': name, 'labels': labels}
        if kind != 'Namespace':
            meta['namespace'] = NS
        return {'apiVersion': version, 'kind': kind, 'metadata': meta, **data}

    yield obj('Namespace', NS)
    for name in profile.WRITERS:
        yield obj('NetworkPolicy', name, spec=policy(name))
    for name, files in configs(hashlib.sha256(token.encode()).hexdigest()).items():
        yield obj('ConfigMap', name, immutable=True, data=files)
    for name, key, value in [('grafana', 'password', password), ('prometheus', 'token', token)]:
        yield obj('Secret', name, type='Opaque', immutable=True,
                  data={key: base64.b64encode(value.encode()).decode()})
    yield obj('Role', 'prometheus', rules=[{'apiGroups': [''], 'resources': ['configmaps'],
                                           'resourceNames': ['prometheus'], 'verbs': ['get']}])
    yield obj('RoleBinding', 'prometheus', roleRef={'kind': 'Role', 'apiGroup': rbac, 'name': 'prometheus'},
              subjects=[{'kind': 'ServiceAccount', 'name': 'platform-broker', 'namespace': 'platform-system'}])
    for name in profile.CLAIMS:
        yield obj('PersistentVolumeClaim', name, spec={'storageClassName': 'local-path',
                  'accessModes': ['ReadWriteOnce'], 'resources': {'requests': {'storage': '1Gi'}}})
    for name, port in PORTS.items():
        yield obj('Service', name, spec={'type': 'ClusterIP', 'selector': {'app': name},
                                         'ports': [{'port': port, 'targetPort': port, 'protocol': 'TCP'}]})
    for name in profile.WRITERS:
        yield obj('Deployment', name, spec=deployment(name, labels))
