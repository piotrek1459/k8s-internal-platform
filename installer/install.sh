#!/usr/bin/env bash
# Initial, single-node Linux installation. No application data is deleted.
set -euo pipefail
REPOSITORY=piotrek1459/k8s-internal-platform
STATE_ROOT=/etc/k8s-internal-platform
TOOL_ROOT=/usr/local/lib/k8s-internal-platform
KUBECONFIG_PATH=/etc/rancher/k3s/k3s.yaml
WORK=
LAN_CONFIG=
HOME_PROFILE=
HOME_INTERFACE=
HOME_ADDRESS=
HOME_PORT=
MANAGEMENT_CIDRS=
APPLICATION_CIDRS=
HOME_JSON=
RENEW_SETUP=false
UPGRADE_CHECK=false
UPGRADE_PREPARE=false

# The release assembler embeds the reviewed Python source before checksumming.
MAINTENANCE_PY_SOURCE=''
MONITORING_PY_SOURCE=''
MONITORING_SETUP_PY_SOURCE=''
MONITORING_PROFILE_PY_SOURCE=''
RECOVERY_PY_SOURCE=''
UPGRADE_PY_SOURCE=''
UPGRADE_TRANSACTION_PY_SOURCE=''
UPGRADE_HOST_PY_SOURCE=''
UPGRADE_PAYLOAD_PY_SOURCE=''
UPGRADE_BASELINES_SOURCE=''
HOME_PY_SOURCE=''
home_source() {
    # Published installers use only the helper covered by their own checksum.
    # An adjacent file is a development-checkout fallback, never an override.
    if [[ -n "$HOME_PY_SOURCE" ]]; then printf '%s' "$HOME_PY_SOURCE"; return; fi
    local sibling
    sibling="$(dirname "${BASH_SOURCE[0]}")/home.py"
    [[ -f "$sibling" ]] || fail 'Home network helper is unavailable; use the complete source checkout or the verified release installer.'
    cat "$sibling"
}
maintenance_source() {
    if [[ -n "$MAINTENANCE_PY_SOURCE" ]]; then printf '%s' "$MAINTENANCE_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/maintenance.py"; fi
}
monitoring_source() {
    if [[ -n "$MONITORING_PY_SOURCE" ]]; then printf '%s' "$MONITORING_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/monitoring.py"; fi
}
monitoring_setup_source() {
    if [[ -n "$MONITORING_SETUP_PY_SOURCE" ]]; then printf '%s' "$MONITORING_SETUP_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/monitoring_setup.py"; fi
}
monitoring_profile_source() {
    if [[ -n "$MONITORING_PROFILE_PY_SOURCE" ]]; then printf '%s' "$MONITORING_PROFILE_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/monitoring_profile.py"; fi
}
recovery_source() {
    if [[ -n "$RECOVERY_PY_SOURCE" ]]; then printf '%s' "$RECOVERY_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/recovery.py"; fi
}
upgrade_source() {
    if [[ -n "$UPGRADE_PY_SOURCE" ]]; then printf '%s' "$UPGRADE_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/upgrade.py"; fi
}
upgrade_baselines_source() {
    if [[ -n "$UPGRADE_BASELINES_SOURCE" ]]; then printf '%s' "$UPGRADE_BASELINES_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/../release/upgrade-baselines.json"; fi
}
upgrade_transaction_source() {
    if [[ -n "$UPGRADE_TRANSACTION_PY_SOURCE" ]]; then printf '%s' "$UPGRADE_TRANSACTION_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/upgrade_transaction.py"; fi
}
upgrade_host_source() {
    if [[ -n "$UPGRADE_HOST_PY_SOURCE" ]]; then printf '%s' "$UPGRADE_HOST_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/upgrade_host.py"; fi
}
upgrade_payload_source() {
    if [[ -n "$UPGRADE_PAYLOAD_PY_SOURCE" ]]; then printf '%s' "$UPGRADE_PAYLOAD_PY_SOURCE"; else cat "$(dirname "${BASH_SOURCE[0]}")/upgrade_payload.py"; fi
}
upgrade_helpers() {
    local directory="$1" name
    mkdir -p "$directory"
    for name in maintenance monitoring monitoring_profile monitoring_setup recovery upgrade upgrade_transaction upgrade_host upgrade_payload home; do
        "${name}_source" > "$directory/$name.py"
    done
    upgrade_baselines_source > "$directory/baselines.json"
}
maintenance_install() {
    if [[ ! -x /usr/bin/age ]]; then
        command -v apt-get >/dev/null || fail 'Maintenance requires age from the supported Debian/Ubuntu repository.'
        apt-get update
        apt-get install -y --no-install-recommends age
    fi
    monitoring_source > "$TOOL_ROOT/monitoring.py"
    monitoring_setup_source > "$TOOL_ROOT/monitoring_setup.py"
    monitoring_profile_source > "$TOOL_ROOT/monitoring_profile.py"
    maintenance_source > "$TOOL_ROOT/maintenance.py"
    recovery_source > "$TOOL_ROOT/recovery.py"
    chmod 0644 "$TOOL_ROOT/monitoring_setup.py" "$TOOL_ROOT/monitoring_profile.py" "$TOOL_ROOT/monitoring.py" "$TOOL_ROOT/maintenance.py" "$TOOL_ROOT/recovery.py"
    cat > /usr/local/sbin/platform-maintenance <<'MAINT_WRAPPER'
#!/bin/sh
exec /usr/bin/python3 /usr/local/lib/k8s-internal-platform/maintenance.py "$@"
MAINT_WRAPPER
    chmod 0755 /usr/local/sbin/platform-maintenance
    if [[ ! -f "$STATE_ROOT/maintenance-identity.json" ]]; then
        python3 -c 'import json,secrets;print(json.dumps({"installationID":secrets.token_hex(6)}))' > "$STATE_ROOT/maintenance-identity.json"
        chmod 0600 "$STATE_ROOT/maintenance-identity.json"
    fi
    local service directory content
    for service in k3s platform-network; do
        [[ "$service" != platform-network || "$HOME_PROFILE" == home-* ]] || continue
        directory="/etc/systemd/system/$service.service.d"
        content=$'[Service]\nExecCondition=+/usr/bin/python3 /usr/local/lib/k8s-internal-platform/maintenance.py boot-check'
        if [[ -e "$directory/90-platform-maintenance.conf" ]]; then
            local upgrade_guard
            upgrade_guard=$'[Service]\nExecCondition=+/usr/bin/python3 /usr/local/lib/k8s-internal-platform-upgrade/upgrade_transaction.py boot-check --service '"$service"
            if [[ ! -L "$directory/90-platform-maintenance.conf" && "$(cat "$directory/90-platform-maintenance.conf")" == "$upgrade_guard" ]]; then continue; fi
            [[ ! -L "$directory/90-platform-maintenance.conf" && "$(cat "$directory/90-platform-maintenance.conf")" == "$content" ]] || fail 'Foreign maintenance startup guard.'
        fi
        install -d -m 0755 "$directory"
        printf '%s\n' "$content" > "$directory/90-platform-maintenance.conf"
        chmod 0644 "$directory/90-platform-maintenance.conf"
    done
    systemctl daemon-reload
    local helpers
    helpers="$(mktemp -d /tmp/platform-upgrade-tools.XXXXXX)"
    upgrade_helpers "$helpers"
    PYTHONDONTWRITEBYTECODE=1 python3 "$helpers/upgrade_transaction.py" install-tools
    rm -rf "$helpers"
}
home_tool() { python3 -c "$(home_source)" "$@"; }
home_configuration() {
    local options=(configure --profile "$HOME_PROFILE" --state "$STATE_ROOT")
    [[ -z "$HOME_INTERFACE" ]] || options+=(--interface "$HOME_INTERFACE")
    [[ -z "$HOME_ADDRESS" ]] || options+=(--address "$HOME_ADDRESS")
    [[ -z "$HOME_PORT" ]] || options+=(--port "$HOME_PORT")
    [[ -z "$MANAGEMENT_CIDRS" ]] || options+=(--management-cidrs "$MANAGEMENT_CIDRS")
    [[ -z "$APPLICATION_CIDRS" ]] || options+=(--application-cidrs "$APPLICATION_CIDRS")
    home_tool "${options[@]}"
}
choose_profile() {
    if [[ -f "$STATE_ROOT/release.env" && ! -f "$STATE_ROOT/home.json" && "$HOME_PROFILE" == home-* ]]; then
        fail 'Changing an existing SSH/supplied-certificate installation to a home profile is unsupported; configuration was retained.'
    fi
    if [[ -f "$STATE_ROOT/home.json" ]]; then
        local installed
        installed="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["profile"])' "$STATE_ROOT/home.json")"
        [[ -z "$HOME_PROFILE" || "$HOME_PROFILE" == "$installed" ]] || fail 'Changing the installed access profile is unsupported; configuration was retained.'
        HOME_PROFILE="$installed"
    fi
    if [[ -z "$HOME_PROFILE" && -n "$LAN_CONFIG" ]]; then
        [[ -z "$HOME_INTERFACE$HOME_ADDRESS$HOME_PORT$MANAGEMENT_CIDRS$APPLICATION_CIDRS" && "$RENEW_SETUP" == false ]] || fail 'Home network options require a home profile.'
        return
    fi
    if [[ -z "$HOME_PROFILE" && -f "$STATE_ROOT/release.env" ]]; then HOME_PROFILE=ssh-only; fi
    if [[ -z "$HOME_PROFILE" ]]; then
        if [[ -t 0 && -t 1 ]]; then
            local choice default=3
            if [[ -r /proc/device-tree/model ]] && grep -q 'Raspberry Pi' /proc/device-tree/model; then default=1; fi
            printf 'Access profile:\n  1) Home HTTP — immediate LAN IP access; passwords/sessions are unencrypted on the LAN\n  2) Home HTTPS — managed certificates; trust the CA once on each client\n  3) SSH only — no LAN listener\n'
            read -r -p "Profile [$default]: " choice
            case "${choice:-$default}" in 1) HOME_PROFILE=home-http ;; 2) HOME_PROFILE=home-https ;; 3) HOME_PROFILE=ssh-only ;; *) fail 'Invalid access profile.' ;; esac
        else fail 'Noninteractive installation requires --profile home-http, home-https or ssh-only.'; fi
    fi
    case "$HOME_PROFILE" in home-http|home-https|ssh-only) ;; *) fail 'Unknown access profile.' ;; esac
    [[ -z "$LAN_CONFIG" ]] || fail '--profile and --lan-config are mutually exclusive.'
    if [[ "$HOME_PROFILE" == ssh-only ]]; then
        [[ -z "$HOME_INTERFACE$HOME_ADDRESS$HOME_PORT$MANAGEMENT_CIDRS$APPLICATION_CIDRS" && "$RENEW_SETUP" == false ]] || fail 'Home network options require a home profile.'
    else
        for command in python3 ip openssl; do command -v "$command" >/dev/null || fail "Home profiles require $command."; done
        HOME_JSON="$(home_configuration)" || fail 'Home network validation failed; select a private interface/address explicitly and check its port/CIDRs.'
    fi
}
home_dependencies() {
    if ! command -v avahi-daemon >/dev/null || ! /usr/bin/python3 -c 'import dbus' 2>/dev/null; then
        command -v apt-get >/dev/null || fail 'Home profiles require avahi-daemon and python3-dbus from the supported Debian/Raspberry Pi OS repositories.'
        printf 'Installing home-network dependencies from the operating-system repositories.\n'
        apt-get update
        apt-get install -y --no-install-recommends avahi-daemon python3-dbus
    fi
    systemctl enable --now avahi-daemon
    if id kip-network >/dev/null 2>&1; then
        [[ -f "$STATE_ROOT/network-agent-owner" && "$(cat "$STATE_ROOT/network-agent-owner")" == "$(id -u kip-network):$(id -g kip-network)" ]] || fail 'The kip-network account is not owned by this installation.'
    else
        useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kip-network
        printf '%s:%s\n' "$(id -u kip-network)" "$(id -g kip-network)" > "$STATE_ROOT/network-agent-owner"
        chmod 0600 "$STATE_ROOT/network-agent-owner"
    fi
}
home_prepare() {
    "$TOOL_ROOT/helm" show values "$WORK/bundle/platform-chart.tgz" | grep '^home:' >/dev/null || fail 'The selected release does not support home profiles; no network configuration was replaced.'
    home_dependencies
    home_source > "$TOOL_ROOT/home.py"
    chmod 0644 "$TOOL_ROOT/home.py"
    printf '%s' "$HOME_JSON" > "$WORK/home.json"
    "$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" create namespace platform-system --dry-run=client -o json |
        "$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" apply -f - >/dev/null
    local options=(prepare --config "$WORK/home.json" --state "$STATE_ROOT" --tools "$TOOL_ROOT" --kubeconfig "$KUBECONFIG_PATH")
    if [[ "$RENEW_SETUP" == true ]]; then
        local status
        status="$("$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" get --raw /api/v1/namespaces/platform-system/services/platform:80/proxy/api/v1/setup/status)" || fail 'Setup state is unavailable; code renewal was refused.'
        python3 -c 'import json,sys; r=json.load(sys.stdin); sys.exit(0 if r.get("initialized") is False else 1)' <<< "$status" || fail 'The administrator already exists; setup-code renewal was refused.'
        options+=(--renew-setup)
    fi
    home_tool "${options[@]}"
    home_tool values --state "$STATE_ROOT" --tools "$TOOL_ROOT" --kubeconfig "$KUBECONFIG_PATH" > "$WORK/home-values.json"
}
home_service() {
    home_tool credentials --state "$STATE_ROOT" --tools "$TOOL_ROOT" --kubeconfig "$KUBECONFIG_PATH"
    local unit=/etc/systemd/system/platform-network.service
    if [[ -e "$unit" ]]; then grep -q '^# Owned by k8s-internal-platform$' "$unit" || fail 'An unrelated platform-network service already exists.'; fi
    cat > "$unit" <<UNIT
# Owned by k8s-internal-platform
[Unit]
Description=Platform LAN discovery and certificate reconciliation
After=k3s.service avahi-daemon.service network-online.target
Wants=network-online.target
Requires=k3s.service avahi-daemon.service
[Service]
User=kip-network
Group=kip-network
ExecStart=/usr/bin/python3 $TOOL_ROOT/home.py agent --state $STATE_ROOT --tools $TOOL_ROOT --kubeconfig $STATE_ROOT/network-agent.kubeconfig
Restart=on-failure
RestartSec=5
RuntimeDirectory=kip-network
RuntimeDirectoryMode=0700
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
RestrictAddressFamilies=AF_UNIX AF_INET
CapabilityBoundingSet=
[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload
    systemctl enable platform-network.service
    systemctl restart platform-network.service
    local status attempt
    for ((attempt=0; attempt<60; attempt++)); do
        status="$("$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" --request-timeout=8s -n platform-system get configmap platform-home-status -o json 2>/dev/null)" || status='{}'
        if python3 -c 'import json,sys; v=json.loads(json.load(sys.stdin).get("data",{}).get("status.json","{}")); sys.exit(0 if v.get("state")=="ready" else 1)' <<< "$status"; then return; fi
        sleep 3
    done
    fail 'Home network integration is not ready. Check systemctl status platform-network and the owned network status; no profile downgrade was applied.'
}
home_instructions() {
    python3 - "$STATE_ROOT/home.json" "$STATE_ROOT/setup.json" <<'PY'
import datetime,json,sys
from pathlib import Path
config=json.loads(Path(sys.argv[1]).read_text())
scheme='http' if config['profile']=='home-http' else 'https'
if scheme=='http':
 print('Home HTTP is unencrypted on the permitted LAN.')
 print('Open http://'+config['address']+':'+str(config['port'])+'/setup in a browser.')
else:
 print('Connect this device: http://'+config['address']+':8080/connect')
 print('After CA trust, open https://'+config['managementHostname']+':'+str(config['port'])+'/setup')
print('The installer-owned setup credential is in '+sys.argv[2]+' (root access only).')
PY
    if [[ "$HOME_PROFILE" == home-https ]]; then
        printf 'Verify the CA fingerprint using this trusted terminal output:\n'
        openssl x509 -in "$STATE_ROOT/pki/ca.crt" -noout -fingerprint -sha256
    fi
    local status
    status="$("$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" get --raw /api/v1/namespaces/platform-system/services/platform:80/proxy/api/v1/setup/status)" || fail 'Setup state is unavailable.'
    if python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("setupAvailable") else 1)' <<< "$status"; then
        if [[ -t 1 ]]; then
            python3 - "$STATE_ROOT/setup.json" <<'PY'
import json,sys
from pathlib import Path
credential=json.loads(Path(sys.argv[1]).read_text())
print('One-time setup code (expires '+credential['expiresAt']+'): '+credential['token'])
PY
        else printf 'Setup code was not printed because output is redirected. Read the protected credential file privately.\n'; fi
    else printf 'Setup is closed or the code expired. Existing administrators use /login; unused expired codes can be renewed with --renew-setup.\n'; fi
}

fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }
usage() {
    cat <<'HELP'
Usage: sudo bash install.sh --version vMAJOR.MINOR.PATCH --profile home-http|home-https|ssh-only [--check] [--prepare-host]
       sudo bash install.sh --version vMAJOR.MINOR.PATCH --check-upgrade --bundle FILE --checksum FILE
       sudo bash install.sh --version vMAJOR.MINOR.PATCH --upgrade-prepare --bundle FILE --checksum FILE --source-bundle FILE --source-checksum FILE --recovery-output FILE --recovery-recipient age1...
       sudo bash install.sh --version v0.1.2 --bundle FILE --checksum FILE
       sudo bash install.sh --version v0.1.2 --lan-config FILE

Installs the pinned K3s release and imports the platform/demo OCI images.
Requires 64-bit Linux, systemd, memory cgroups, 2 GiB RAM and 6 GiB free disk.
--check performs read-only host checks without downloading or installing.
--check-upgrade assesses an already downloaded target bundle against an owned
installation, without downloading, installing, stopping services or creating a backup.
--upgrade-prepare fences and stops the owned source, creates protected recovery
material and waits for independent off-device archive verification. Then use
platform-upgrade apply --receipt FILE. Interrupted work uses platform-upgrade
status/resume/recover. Ordinary installation never bypasses the version guard.
It prints JSON; exit 0 means compatible inputs, 2 means a blocked assessment.
An assessment never enables or performs an upgrade; cross-version installs remain refused.
--prepare-host may enable Raspberry Pi memory cgroups in the boot command line;
a manual reboot is required (exit status 20). No reboot is performed automatically.
An unrelated K3s installation is never replaced. Same-version reruns retain data;
upgrading a different installed platform version is not supported by this installer.
--lan-config enables private HTTPS on an existing same-version installation.
Requires Python 3, OpenSSL and an existing TLS Secret; see the LAN setup guide.
The validated configuration is retained on subsequent same-version reruns.
Home profiles configure LAN access and automatic app names during installation.
Optional: --interface NAME --bind-address IPv4 --port PORT
          --management-cidrs CIDR,... --application-cidrs CIDR,...
--renew-setup rotates an expired unused setup code; existing accounts are retained.
Home HTTPS requires one-time CA trust per client; home HTTP is unencrypted.
Profile/address migration is refused. No public internet route is created.
HELP
}

# Pure validation/conversion. JSON is parsed as data, never sourced or evaluated.
lan_values() {
    python3 - "$1" <<'PY'
import ipaddress,json,re,sys
try:
    with open(sys.argv[1]) as stream: config=json.load(stream)
    required={'address','httpsPort','allowedCIDRs','managementHostname','applicationDomain','tlsSecretName'}
    if not isinstance(config,dict) or set(config)!=required: raise ValueError('expected exactly the documented LAN fields')
    private=[ipaddress.ip_network(value) for value in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]
    if not isinstance(config['address'],str): raise ValueError('listener address must be a string')
    address=ipaddress.ip_address(config['address'])
    if address.version!=4 or not any(address in network for network in private): raise ValueError('listener must bind a specific RFC1918 IPv4 address')
    if type(config['httpsPort']) is not int or not 1024<=config['httpsPort']<=65535: raise ValueError('HTTPS port must be between 1024 and 65535')
    ranges=config['allowedCIDRs']
    if not isinstance(ranges,list) or not ranges or len(ranges)!=len(set(ranges)): raise ValueError('non-empty unique source CIDRs are required')
    for value in ranges:
        if not isinstance(value,str): raise ValueError('source CIDRs must be strings')
        network=ipaddress.ip_network(value,strict=True)
        if network.version!=4 or not any(network.subnet_of(parent) for parent in private): raise ValueError('source CIDRs must be RFC1918 IPv4 subnets')
    label=r'[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?'
    for field in ('managementHostname','applicationDomain'):
        name=config[field]
        if not isinstance(name,str) or len(name)>253 or not re.fullmatch(label+r'(?:\.'+label+r')+',name): raise ValueError('valid lowercase DNS names are required')
    host,domain=config['managementHostname'],config['applicationDomain']
    if host==domain or host.endswith('.'+domain): raise ValueError('management hostname must be outside the application domain')
    if not isinstance(config['tlsSecretName'],str) or not re.fullmatch(label,config['tlsSecretName']): raise ValueError('TLS Secret name must be a DNS label')
    print(json.dumps({'privateLAN':{'enabled':True,**config}},sort_keys=True))
except (ValueError,TypeError,KeyError,OSError) as error:
    sys.exit('Invalid LAN configuration: '+str(error))
PY
}

check_lan_address() {
    python3 - "$LAN_CONFIG" <<'PY'
import json,subprocess,sys
with open(sys.argv[1]) as stream: address=json.load(stream)['address']
try: interfaces=json.loads(subprocess.check_output(['ip','-j','-4','address','show']))
except (OSError,subprocess.CalledProcessError,ValueError): sys.exit('LAN setup requires iproute2 IPv4 address inspection')
if not any(item.get('local')==address for interface in interfaces for item in interface.get('addr_info',[])):
    sys.exit('Configured private listener address is not assigned to this host')
PY
}

check_lan_chart() {
    "$TOOL_ROOT/helm" show values "$WORK/bundle/platform-chart.tgz" | grep '^privateLAN:' >/dev/null ||
        fail 'This release bundle does not support private LAN HTTPS; use a matching installer and LAN-capable release.'
}

check_lan_certificate() {
    local secret hostname domain
    read -r secret hostname domain < <(python3 - "$WORK/lan-values.json" <<'PY'
import json,sys
with open(sys.argv[1]) as stream: config=json.load(stream)['privateLAN']
print(config['tlsSecretName'],config['managementHostname'],config['applicationDomain'])
PY
)
    "$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" -n platform-system get secret "$secret" -o json > "$WORK/tls-secret.json" || fail 'Create the documented TLS Secret before enabling LAN HTTPS.'
    python3 - "$WORK" <<'PY'
import base64,json,pathlib,sys
folder=pathlib.Path(sys.argv[1])
with (folder/'tls-secret.json').open() as stream: secret=json.load(stream)
if secret.get('type')!='kubernetes.io/tls': sys.exit('LAN certificate requires a kubernetes.io/tls Secret')
for key in ('tls.crt','tls.key'):
    try: value=base64.b64decode(secret['data'][key],validate=True)
    except (KeyError,ValueError): sys.exit('TLS Secret is missing valid certificate/key data')
    path=folder/key;path.write_bytes(value);path.chmod(0o600)
PY
    openssl x509 -in "$WORK/tls.crt" -noout -checkend 86400 >/dev/null || fail 'LAN certificate must remain valid for at least 24 hours.'
    openssl x509 -in "$WORK/tls.crt" -noout -startdate > "$WORK/tls-start"
    python3 - "$WORK/tls-start" <<'PY'
import pathlib,ssl,sys,time
start=pathlib.Path(sys.argv[1]).read_text().split('=',1)[1].strip()
if ssl.cert_time_to_seconds(start)>time.time(): sys.exit('LAN certificate is not valid yet')
PY
    # OpenSSL 3.0 x509 -checkhost can exit 0 for a mismatch. Verification reports
    # failure reliably. Trust this exact leaf only for the local identity check;
    # client CA/chain trust remains a separate administrator responsibility.
    openssl verify -trusted "$WORK/tls.crt" -partial_chain -verify_hostname "$hostname" \
        "$WORK/tls.crt" >/dev/null || fail 'LAN certificate does not cover the management hostname.'
    # Require the wildcard itself, rather than accepting only one test hostname.
    openssl x509 -in "$WORK/tls.crt" -noout -ext subjectAltName > "$WORK/tls-san"
    python3 - "$WORK/tls-san" "$domain" <<'PY'
import pathlib,re,sys
names=re.findall(r'DNS:([^,\s]+)',pathlib.Path(sys.argv[1]).read_text())
if '*.'+sys.argv[2] not in names: sys.exit('LAN certificate must cover the exact wildcard application domain')
PY
    openssl x509 -in "$WORK/tls.crt" -noout -pubkey | openssl pkey -pubin -outform DER > "$WORK/cert-public.der"
    openssl pkey -in "$WORK/tls.key" -passin pass: -pubout -outform DER > "$WORK/key-public.der" || fail 'LAN key must be readable without a passphrase.'
    cmp -s "$WORK/cert-public.der" "$WORK/key-public.der" || fail 'LAN certificate and key do not match.'
}
cleanup() {
    if [[ -n "$WORK" && "$WORK" == /tmp/platform-install.* && -d "$WORK" ]]; then
        find "$WORK" -depth -delete
    fi
}
architecture() {
    case "$1" in aarch64|arm64) printf 'arm64\n' ;; x86_64|amd64) printf 'amd64\n' ;; *) fail 'Only 64-bit ARM64 and AMD64 are supported; 32-bit Raspberry Pi OS is unsupported.' ;; esac
}
# Pure transformation, also exercised by regression tests. Keep the required
# kernel arguments on the existing single command line.
memory_cgroup_cmdline() {
    awk '
        NF { lines++; for (i=1; i<=NF; i++) {
            if ($i != "cgroup_disable=memory" && $i != "cgroup_memory=0" && $i != "cgroup_memory=1" && $i != "cgroup_enable=memory") {
                printf "%s%s", separator, $i; separator=" "
            }
        }}
        END { if (lines != 1) exit 1; printf "%scgroup_memory=1 cgroup_enable=memory\n", separator }
    ' "$1"
}
prepare_memory_cgroup() {
    [[ "$PREPARE_HOST" == true ]] || fail 'Memory cgroups are unavailable. On Raspberry Pi OS, rerun with --prepare-host to back up and update the boot command line, then reboot manually. See INSTALL.md.'
    [[ -r /proc/device-tree/model ]] && grep -q 'Raspberry Pi' /proc/device-tree/model || fail '--prepare-host only supports Raspberry Pi boot configuration.'
    local path=/boot/firmware/cmdline.txt updated backup
    [[ -f "$path" ]] || path=/boot/cmdline.txt
    [[ -f "$path" && ! -L "$path" ]] || fail 'A regular Raspberry Pi boot command-line file was not found.'
    updated="$(memory_cgroup_cmdline "$path")" || fail 'The boot command line must contain exactly one non-empty line; no files were changed.'
    backup="$path.platform-backup-$(date -u +%Y%m%dT%H%M%S)-$$"
    cp -p "$path" "$backup"
    printf '%s\n' "$updated" > "$path"
    printf 'Memory cgroup boot settings saved. Backup: %s\nReboot the host, then rerun the installer without --prepare-host.\n' "$backup"
    exit 20
}
preflight() {
    [[ "$(uname -s)" == Linux ]] || fail 'The host installer requires Linux.'
    [[ "$(id -u)" == 0 ]] || fail 'Run the installer with sudo.'
    for command in curl tar sha256sum awk grep systemctl systemd-run install df sort uniq ln python3; do
        command -v "$command" >/dev/null || fail "Missing required host tool: $command"
    done
    [[ "$(cat /proc/1/comm)" == systemd ]] || fail 'A systemd-based host is required.'
    ARCH="$(architecture "$(uname -m)")"
    local memory disk
    memory="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
    disk="$(df -Pk /var/lib | awk 'END {print $4}')"
    (( memory >= 2097152 )) || fail 'Installation requires at least 2 GiB RAM.'
    (( disk >= 6291456 )) || fail 'At least 6 GiB free space under /var/lib is required.'
    if [[ -e /var/lib/k8s-internal-platform-maintenance/journal.json ]]; then
        python3 -c 'import json;from pathlib import Path;p=Path("/var/lib/k8s-internal-platform-maintenance/journal.json");assert not p.is_symlink() and p.stat().st_uid==0 and not p.stat().st_mode&0o077;assert json.loads(p.read_text())["phase"]=="complete"' || fail 'Finish interrupted maintenance before installation.'
    fi
    if [[ -e "$STATE_ROOT/owner" ]]; then
        [[ "$(cat "$STATE_ROOT/owner")" == "$REPOSITORY" ]] || fail 'The installation marker belongs to another installation.'
        if [[ -f "$STATE_ROOT/release.env" ]]; then
            local installed
            installed="$(awk -F= '$1=="PLATFORM_VERSION" {print $2}' "$STATE_ROOT/release.env")"
            [[ "$installed" == "$REQUESTED_VERSION" || "$UPGRADE_CHECK" == true || "$UPGRADE_PREPARE" == true ]] || fail "Installed version $installed differs; cross-version upgrades require a verified backup/upgrade procedure."
        fi
    elif [[ -e /usr/local/bin/k3s || -e /etc/rancher/k3s || -e /var/lib/rancher/k3s || -e /etc/systemd/system/k3s.service || -e "$STATE_ROOT" || -e "$TOOL_ROOT" ]]; then
        fail 'Existing K3s/platform state is not owned by this installer; no files were changed.'
    fi
    if [[ -f /sys/fs/cgroup/cgroup.controllers ]]; then
        grep -qw memory /sys/fs/cgroup/cgroup.controllers || prepare_memory_cgroup
    else
        awk '$1=="memory" && $4==1 {found=1} END {exit !found}' /proc/cgroups || prepare_memory_cgroup
    fi
    home_tool host-network-check
    printf 'Host checks passed: linux/%s.\n' "$ARCH"
}
check_upgrade() {
    local bundle="$1" checksum="$2"
    preflight >&2
    WORK="$(mktemp -d /tmp/platform-install.XXXXXX)"
    trap cleanup EXIT
    verify_bundle "$bundle" "$checksum"
    load_metadata
    mkdir "$WORK/helpers"
    monitoring_source > "$WORK/helpers/monitoring.py"
    maintenance_source > "$WORK/helpers/maintenance.py"
    recovery_source > "$WORK/helpers/recovery.py"
    upgrade_source > "$WORK/helpers/upgrade.py"
    upgrade_baselines_source > "$WORK/helpers/baselines.json"
    PYTHONDONTWRITEBYTECODE=1 python3 "$WORK/helpers/upgrade.py" --bundle "$WORK/bundle" \
        --version "$REQUESTED_VERSION" --arch "$ARCH" --baselines "$WORK/helpers/baselines.json"
}
prepare_upgrade() {
    local bundle="$1" checksum="$2" source_bundle="$3" source_checksum="$4" output="$5" recipient="$6"
    preflight >&2
    WORK="$(mktemp -d /tmp/platform-install.XXXXXX)"
    trap cleanup EXIT
    verify_bundle "$bundle" "$checksum"
    load_metadata
    upgrade_helpers "$WORK/helpers"
    PYTHONDONTWRITEBYTECODE=1 python3 "$WORK/helpers/upgrade_transaction.py" prepare \
        --bundle "$WORK/bundle" --source-bundle "$source_bundle" --source-checksum "$source_checksum" \
        --output "$output" --recipient "$recipient"
}
download() {
    curl --proto '=https' --tlsv1.2 -fsSL --retry 3 --connect-timeout 15 --max-time 900 --max-filesize 1073741824 "$1" -o "$2"
}
verify_bundle() {
    local bundle="$1" checksum="$2" expected="platform-v$REQUESTED_VERSION-linux-$ARCH.tar.gz" record name
    [[ -f "$bundle" && -f "$checksum" ]] || fail 'Bundle and checksum files are required.'
    record="$(awk -v name="$expected" '$2==name {print $1}' "$checksum")"
    [[ "$record" =~ ^[0-9a-f]{64}$ ]] || fail 'Expected exactly one release bundle SHA-256 record.'
    [[ "$(sha256sum "$bundle" | awk '{print $1}')" == "$record" ]] || fail 'Bundle SHA-256 does not match; installation was not started.'
    tar -tzf "$bundle" > "$WORK/members"
    [[ -z "$(sort "$WORK/members" | uniq -d)" ]] || fail 'Duplicate bundle members are not allowed.'
    while IFS= read -r name; do
        case "$name" in release.env|release.json|platform-chart.tgz|namespace.yaml|platform-image.oci.tar|demo-v1.oci.tar|demo-v2.oci.tar|demo-v3.oci.tar|persistence-v1.oci.tar|persistence-v2.oci.tar) ;; *) fail "Unexpected bundle member: $name" ;; esac
    done < "$WORK/members"
    # Validate types before root extracts anything: a listed, expected filename
    # must not be a link or device. Assessment must never modify host paths.
    python3 - "$bundle" <<'PY'
import sys,tarfile
with tarfile.open(sys.argv[1], 'r:gz') as archive:
    for member in archive:
        limit = 1024*1024 if member.name in ('release.env','release.json') else 1024*1024*1024
        if not member.isfile() or member.size > limit:
            sys.exit('Error: Bundle members must be bounded regular files; nothing was extracted.')
PY
    mkdir "$WORK/bundle"
    tar --no-same-owner --no-same-permissions -xzf "$bundle" -C "$WORK/bundle"
    for name in release.env release.json platform-chart.tgz namespace.yaml platform-image.oci.tar demo-v1.oci.tar demo-v2.oci.tar demo-v3.oci.tar persistence-v1.oci.tar persistence-v2.oci.tar; do
        [[ -f "$WORK/bundle/$name" && ! -L "$WORK/bundle/$name" ]] || fail "Missing/non-regular bundle file: $name"
    done
}
load_metadata() {
    local key value
    while IFS='=' read -r key value; do
        case "$key" in PLATFORM_COMMIT|PLATFORM_VERSION|PLATFORM_ARCH|K3S_VERSION|HELM_VERSION|PLATFORM_IMAGE|DEMO_V1_IMAGE|DEMO_V2_IMAGE|DEMO_V3_IMAGE|PERSISTENCE_V1_IMAGE|PERSISTENCE_V2_IMAGE) ;; *) fail 'Unexpected release metadata key.' ;; esac
        [[ "$value" =~ ^[A-Za-z0-9._@:+/-]+$ ]] || fail 'Invalid release metadata value.'
        printf -v "$key" '%s' "$value"
    done < "$WORK/bundle/release.env"
    [[ "${PLATFORM_COMMIT:-}" =~ ^[0-9a-f]{40}$ ]] || fail 'Missing release source identity.'
    [[ "${PLATFORM_VERSION:-}" == "$REQUESTED_VERSION" && "${PLATFORM_ARCH:-}" == "$ARCH" ]] || fail 'Release version or architecture does not match this installation.'
    [[ "${K3S_VERSION:-}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+\+k3s[0-9]+$ ]] || fail 'Invalid K3s version pin.'
    [[ "${HELM_VERSION:-}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail 'Invalid Helm version pin.'
    for key in PLATFORM_IMAGE DEMO_V1_IMAGE DEMO_V2_IMAGE DEMO_V3_IMAGE PERSISTENCE_V1_IMAGE PERSISTENCE_V2_IMAGE; do
        value="${!key:-}"
        [[ "$value" =~ ^platform\.local/[a-z0-9-]+@sha256:[0-9a-f]{64}$ ]] || fail 'Invalid bundled image digest reference.'
    done
}
install_helm() {
    local archive="helm-$HELM_VERSION-linux-$ARCH.tar.gz"
    download "https://get.helm.sh/$archive" "$WORK/$archive"
    download "https://get.helm.sh/$archive.sha256sum" "$WORK/helm.sha256"
    (cd "$WORK" && sha256sum -c helm.sha256)
    tar -xzf "$WORK/$archive" -C "$WORK"
    install -d -m 0755 "$TOOL_ROOT"
    install -m 0755 "$WORK/linux-$ARCH/helm" "$TOOL_ROOT/helm"
}
install_k3s() {
    home_tool host-network-prepare
    if [[ -x /usr/local/bin/k3s ]]; then
        [[ "$(/usr/local/bin/k3s --version | awk 'NR==1 {print $3}')" == "$K3S_VERSION" ]] || fail 'Existing managed K3s version differs from the release pin.'
        systemctl start k3s
    else
        install -d -m 0700 "$STATE_ROOT" /etc/rancher/k3s
        printf '%s\n' "$REPOSITORY" > "$STATE_ROOT/owner"
        cat > /etc/rancher/k3s/config.yaml <<'CONFIG'
write-kubeconfig-mode: "0600"
secrets-encryption: true
disable:
  - traefik
  - servicelb
CONFIG
        chmod 0600 /etc/rancher/k3s/config.yaml
        download "https://raw.githubusercontent.com/k3s-io/k3s/$K3S_VERSION/install.sh" "$WORK/k3s-install.sh"
        INSTALL_K3S_VERSION="$K3S_VERSION" INSTALL_K3S_EXEC=server sh "$WORK/k3s-install.sh"
    fi
    # Explicit multicall names avoid dependence on global tool aliases.
    ln -sfn /usr/local/bin/k3s "$TOOL_ROOT/kubectl"
    ln -sfn /usr/local/bin/k3s "$TOOL_ROOT/ctr"
    local attempt
    for ((attempt=0; attempt<60; attempt++)); do
        if "$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" --request-timeout=5s get nodes -o name 2>/dev/null | grep -q '^node/'; then
            "$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" wait --for=condition=Ready nodes --all --timeout=180s
            return
        fi
        sleep 2
    done
    fail 'K3s did not register a node; inspect sudo journalctl -u k3s.'
}
install_platform() {
    local key image archive
    local lan_options=()
    if [[ -n "$LAN_CONFIG" ]]; then
        check_lan_chart
        lan_values "$LAN_CONFIG" > "$WORK/lan-values.json"
        check_lan_certificate
        lan_options=(--values "$WORK/lan-values.json" --atomic --cleanup-on-fail)
    fi
    if [[ "$HOME_PROFILE" == home-* ]]; then
        home_prepare
        lan_options=(--values "$WORK/home-values.json" --atomic --cleanup-on-fail)
    fi
    for key in PLATFORM_IMAGE DEMO_V1_IMAGE DEMO_V2_IMAGE DEMO_V3_IMAGE PERSISTENCE_V1_IMAGE PERSISTENCE_V2_IMAGE; do
        image="${!key}"
        case "$key" in PLATFORM_IMAGE) archive=platform-image.oci.tar ;; DEMO_V1_IMAGE) archive=demo-v1.oci.tar ;; DEMO_V2_IMAGE) archive=demo-v2.oci.tar ;; DEMO_V3_IMAGE) archive=demo-v3.oci.tar ;; PERSISTENCE_V1_IMAGE) archive=persistence-v1.oci.tar ;; PERSISTENCE_V2_IMAGE) archive=persistence-v2.oci.tar ;; esac
        "$TOOL_ROOT/ctr" --namespace k8s.io images import --local --digests --base-name "${image%@*}" "$WORK/bundle/$archive"
    done
    "$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" apply -f "$WORK/bundle/namespace.yaml"
    "$TOOL_ROOT/helm" --kubeconfig "$KUBECONFIG_PATH" upgrade --install platform "$WORK/bundle/platform-chart.tgz" \
        --namespace platform-system --create-namespace \
        --set-string "image.repository=${PLATFORM_IMAGE%@*}" --set-string "image.digest=${PLATFORM_IMAGE#*@}" \
        --set image.pullPolicy=Never "${lan_options[@]}" --wait --timeout 180s
    local attempt response
    for ((attempt=0; attempt<30; attempt++)); do
        response="$("$TOOL_ROOT/kubectl" --kubeconfig "$KUBECONFIG_PATH" --request-timeout=10s get --raw /api/v1/namespaces/platform-system/services/platform:80/proxy/readyz 2>/dev/null)" || response='{}'
        if grep -Eq '"status":[[:space:]]*"ready"' <<< "$response" && grep -Eq '"cluster":[[:space:]]*"available"' <<< "$response"; then
            install -m 0600 "$WORK/bundle/release.env" "$STATE_ROOT/release.env"
            install -m 0600 "$WORK/bundle/release.json" "$STATE_ROOT/release.json"
            maintenance_install
            if [[ -n "$LAN_CONFIG" ]]; then
                python3 - "$WORK/lan-values.json" "$WORK/lan-config.json" <<'PY'
import json,sys
with open(sys.argv[1]) as stream: config=json.load(stream)['privateLAN']
del config['enabled']
with open(sys.argv[2],'w') as stream: json.dump(config,stream,sort_keys=True)
PY
                install -m 0600 "$WORK/lan-config.json" "$STATE_ROOT/private-lan.json"
                printf 'Private HTTPS configured. Verify local DNS and certificate trust using the LAN setup guide.\n'
            fi
            printf 'Installed platform v%s. Metadata is retained across same-version reruns.\n' "$PLATFORM_VERSION"
            if [[ "$HOME_PROFILE" == home-* ]]; then home_service; home_instructions; return; fi
            printf 'On the Pi: sudo %s/kubectl --kubeconfig %s -n platform-system port-forward --address 127.0.0.1 service/platform 8080:80\n' "$TOOL_ROOT" "$KUBECONFIG_PATH"
            if [[ -z "$LAN_CONFIG" ]]; then
                printf 'Use an SSH local forward and open http://127.0.0.1:8080/setup. Retrieve the token from current broker logs.\n'
            else
                printf 'Secure cookies are enabled. Use HTTPS, including the documented TLS/SSH fallback; plain-HTTP session forwarding is not the LAN fallback.\n'
            fi
            return
        fi
        sleep 2
    done
    fail 'Platform readiness was not established. Inspect broker logs with the installer-owned kubectl documented in INSTALL.md.'
}
main() {
    REQUESTED_VERSION=; PREPARE_HOST=false; local bundle= checksum= check=false source_bundle= source_checksum= recovery_output= recovery_recipient=
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -h|--help) usage; return ;;
            --check) check=true; shift ;;
            --check-upgrade) UPGRADE_CHECK=true; shift ;;
            --upgrade-prepare) UPGRADE_PREPARE=true; shift ;;
            --renew-setup) RENEW_SETUP=true; shift ;;
            --prepare-host) PREPARE_HOST=true; shift ;;
            --version|--bundle|--checksum|--lan-config|--profile|--interface|--bind-address|--port|--management-cidrs|--application-cidrs|--source-bundle|--source-checksum|--recovery-output|--recovery-recipient)
                [[ $# -ge 2 ]] || fail "Missing value for $1"
                case "$1" in --version) REQUESTED_VERSION="${2#v}" ;; --bundle) bundle="$2" ;; --checksum) checksum="$2" ;; --source-bundle) source_bundle="$2" ;; --source-checksum) source_checksum="$2" ;; --recovery-output) recovery_output="$2" ;; --recovery-recipient) recovery_recipient="$2" ;; --lan-config) LAN_CONFIG="$2" ;; --profile) HOME_PROFILE="$2" ;; --interface) HOME_INTERFACE="$2" ;; --bind-address) HOME_ADDRESS="$2" ;; --port) HOME_PORT="$2" ;; --management-cidrs) MANAGEMENT_CIDRS="$2" ;; --application-cidrs) APPLICATION_CIDRS="$2" ;; esac
                shift 2 ;;
            *) fail "Unknown argument: $1" ;;
        esac
    done
    [[ "$REQUESTED_VERSION" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || fail 'Supply --version vMAJOR.MINOR.PATCH.'
    [[ ( -z "$bundle" && -z "$checksum" ) || ( -n "$bundle" && -n "$checksum" ) ]] || fail '--bundle and --checksum must be supplied together.'
    if [[ "$UPGRADE_PREPARE" == true ]]; then
        [[ "$UPGRADE_CHECK" == false && "$check" == false && "$PREPARE_HOST" == false && "$RENEW_SETUP" == false && -n "$bundle" && -n "$source_bundle" && -n "$source_checksum" && -n "$recovery_output" && -n "$recovery_recipient" && -z "$LAN_CONFIG$HOME_PROFILE$HOME_INTERFACE$HOME_ADDRESS$HOME_PORT$MANAGEMENT_CIDRS$APPLICATION_CIDRS" ]] || fail '--upgrade-prepare requires target/source bundles, checksums and recovery output/recipient; installation/network options cannot be combined.'
        prepare_upgrade "$bundle" "$checksum" "$source_bundle" "$source_checksum" "$recovery_output" "$recovery_recipient"
        return
    fi
    [[ -z "$source_bundle$source_checksum$recovery_output$recovery_recipient" ]] || fail 'Recovery/source options require --upgrade-prepare.'
    if [[ "$UPGRADE_CHECK" == true ]]; then
        [[ -n "$bundle" && "$check" == false && "$PREPARE_HOST" == false && "$RENEW_SETUP" == false && -z "$LAN_CONFIG$HOME_PROFILE$HOME_INTERFACE$HOME_ADDRESS$HOME_PORT$MANAGEMENT_CIDRS$APPLICATION_CIDRS" ]] || fail '--check-upgrade requires --bundle and --checksum and cannot be combined with installation/network options.'
        check_upgrade "$bundle" "$checksum"
        return
    fi
    [[ "$check" != true || "$PREPARE_HOST" != true ]] || fail '--check is read-only and cannot be combined with --prepare-host.'
    if [[ -z "$LAN_CONFIG" && -f "$STATE_ROOT/private-lan.json" ]]; then LAN_CONFIG="$STATE_ROOT/private-lan.json"; fi
    if [[ -n "$LAN_CONFIG" ]]; then
        command -v python3 >/dev/null && command -v openssl >/dev/null || fail 'Private LAN setup requires Python 3 and OpenSSL.'
        lan_values "$LAN_CONFIG" >/dev/null
        check_lan_address
        if [[ -f "$STATE_ROOT/private-lan.json" ]]; then
            [[ "$(lan_values "$LAN_CONFIG")" == "$(lan_values "$STATE_ROOT/private-lan.json")" ]] || fail 'Changing installed LAN settings is not supported; existing configuration was retained.'
        fi
    fi
    preflight
    choose_profile
    [[ "$check" != true || "$RENEW_SETUP" == false ]] || fail '--check cannot renew a setup code.'
    if [[ "$check" == true ]]; then return 0; fi
    [[ -z "$LAN_CONFIG" || -x "$TOOL_ROOT/kubectl" ]] || fail 'Install without LAN first, then create the TLS Secret and rerun with --lan-config.'
    WORK="$(mktemp -d /tmp/platform-install.XXXXXX)"
    trap cleanup EXIT
    if [[ -z "$bundle" ]]; then
        local filename="platform-v$REQUESTED_VERSION-linux-$ARCH.tar.gz"
        bundle="$WORK/$filename"; checksum="$WORK/SHA256SUMS"
        download "https://github.com/$REPOSITORY/releases/download/v$REQUESTED_VERSION/$filename" "$bundle"
        download "https://github.com/$REPOSITORY/releases/download/v$REQUESTED_VERSION/SHA256SUMS" "$checksum"
    fi
    verify_bundle "$bundle" "$checksum"
    load_metadata
    install -d -m 0700 "$STATE_ROOT"
    printf '%s\n' "$REPOSITORY" > "$STATE_ROOT/owner"
    install_helm
    install_k3s
    install_platform
}
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then main "$@"; fi
