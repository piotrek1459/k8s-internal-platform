#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../../scripts/lib/dev-common.sh"
require_helm

"$PLATFORM_HELM" lint --strict "$PLATFORM_CHART" --values "$PLATFORM_VALUES"
"$PLATFORM_HELM" template demo "$PLATFORM_CHART" --namespace "$PLATFORM_NAMESPACE" --values "$PLATFORM_VALUES" >/dev/null
"$PLATFORM_HELM" template demo "$PLATFORM_CHART" --namespace "$PLATFORM_NAMESPACE" --values "$PLATFORM_VALUES" \
    --set replicas=0,ingress.enabled=false,probes.readiness.type=tcp >/dev/null
"$PLATFORM_HELM" template demo "$PLATFORM_CHART" --namespace "$PLATFORM_NAMESPACE" --values "$PLATFORM_VALUES" \
    --set-string image.tag= --set-string "image.digest=sha256:$(printf '%064d' 0)" >/dev/null
"$PLATFORM_HELM" template demo "$PLATFORM_CHART" --namespace "$PLATFORM_NAMESPACE" --values "$PLATFORM_VALUES" \
    --values "$PLATFORM_CHART/examples/local-port-9090.yaml" >/dev/null

expect_invalid() {
    local label="$1"
    shift
    if "$PLATFORM_HELM" template demo "$PLATFORM_CHART" --values "$PLATFORM_VALUES" "$@" >/dev/null 2>&1; then
        printf 'Expected chart validation to reject %s.\n' "$label" >&2
        exit 1
    fi
    printf 'Rejected invalid configuration: %s.\n' "$label"
}
expect_invalid 'negative replicas' --set replicas=-1
expect_invalid 'out-of-range port' --set containerPort=65536
expect_invalid 'missing image selector' --set-string image.tag=
expect_invalid 'tag and digest together' --set-string "image.digest=sha256:$(printf '%064d' 0)"
expect_invalid 'missing application identity' --set-string appId=
expect_invalid 'public entrypoint' --set ingress.entrypoint=web
expect_invalid 'missing ingress hostname' --set-string ingress.hostname=
expect_invalid 'disabled readiness' --set probes.readiness.enabled=false
expect_invalid 'duplicated environment variable' --set-string env.TOKEN=example \
    --set-string 'secretRefs[0].name=TOKEN,secretRefs[0].secretName=existing,secretRefs[0].key=value'
for probe in readiness startup liveness; do
    # null removes the default path during Helm's values merge. Merely omitting
    # the override would retain the default and would not test a missing path.
    "$PLATFORM_HELM" template demo "$PLATFORM_CHART" --values "$PLATFORM_VALUES" \
        --set "probes.$probe.enabled=true,probes.$probe.type=tcp,probes.$probe.path=null" >/dev/null
    "$PLATFORM_HELM" template demo "$PLATFORM_CHART" --values "$PLATFORM_VALUES" \
        --set "probes.$probe.enabled=true,probes.$probe.type=tcp" \
        --set-string "probes.$probe.path=ignored-for-tcp" >/dev/null
    expect_invalid "$probe HTTP probe without a path" \
        --set "probes.$probe.enabled=true,probes.$probe.path=null"
    expect_invalid "$probe HTTP probe with a relative path" \
        --set "probes.$probe.enabled=true" --set-string "probes.$probe.path=readyz"
    expect_invalid "$probe HTTP probe with an empty path" \
        --set "probes.$probe.enabled=true" --set-string "probes.$probe.path="
done
"$PLATFORM_HELM" template demo "$PLATFORM_CHART" --values "$PLATFORM_VALUES" \
    --set storage.claimName=data-owned,storage.mountPath=/data,replicas=1 >/dev/null
expect_invalid 'multiple persistent writers' --set storage.claimName=data-owned,storage.mountPath=/data,replicas=2
expect_invalid 'persistent system mount' --set storage.claimName=data-owned,storage.mountPath=/var/run/secrets
expect_invalid 'persistent path traversal' --set storage.claimName=data-owned,storage.mountPath=/data/../etc
printf 'Chart rendering and input validation passed.\n'

# The broker embeds a copy of this chart (broker/internal/helm/chart) so it ships
# as a single binary. Verify the embedded copy matches the canonical chart for the
# files they share; the broker copy intentionally omits examples/ and README.md.
embedded="$PLATFORM_ROOT/broker/internal/helm/chart"
if [[ -d "$embedded" ]]; then
    for rel in Chart.yaml values.yaml values.schema.json .helmignore \
        templates/_helpers.tpl templates/deployment.yaml templates/ingress.yaml templates/service.yaml; do
        if ! diff -q "$PLATFORM_CHART/$rel" "$embedded/$rel" >/dev/null 2>&1; then
            printf 'Embedded broker chart is out of sync with the canonical chart: %s\n' "$rel" >&2
            printf 'Re-copy deploy/helm/application into broker/internal/helm/chart.\n' >&2
            exit 1
        fi
    done
    printf 'Embedded broker chart matches the canonical chart.\n'
fi

# Lint and render the platform (broker) chart. A tag is supplied so the image
# selector is satisfied; the real install pins a digest.
platform_chart="$PLATFORM_ROOT/deploy/helm/platform"
if [[ -d "$platform_chart" ]]; then
    "$PLATFORM_HELM" lint --strict "$platform_chart" --set image.tag=dev
    "$PLATFORM_HELM" template platform "$platform_chart" \
        --namespace platform-system --set image.tag=dev >/dev/null
    printf 'Platform chart lint and render passed.\n'
    python3 "$PLATFORM_ROOT/tests/checks/public_gateway.py" "$PLATFORM_HELM"
    lan_options=(--set privateLAN.enabled=true --set-string privateLAN.address=192.168.68.227
        --set-string 'privateLAN.allowedCIDRs[0]=192.168.68.0/24'
        --set privateLAN.managementHostname=platform.home.arpa,privateLAN.applicationDomain=apps.home.arpa)
    "$PLATFORM_HELM" template platform "$platform_chart" --namespace platform-system --set image.tag=dev "${lan_options[@]}" |
        python3 -c '
import sys, yaml
objects = list(yaml.safe_load_all(sys.stdin))
controller = next(o for o in objects if o["kind"] == "Deployment" and o["metadata"]["name"] == "platform-private")
args = controller["spec"]["template"]["spec"]["containers"][0]["args"]
assert args.count("--providers.kubernetesingress.nativelbbydefault=true") == 1
assert "--providers.kubernetesingress.ingressclass=platform-private" in args
assert "--providers.kubernetesingress.namespaces=platform-system,platform-apps" in args
assert not any(a.startswith(("--api.insecure=", "--providers.kubernetesingress.throttleduration=")) for a in args)
print("Private controller uses native Service routing within its class/namespace scope.")
'
    for invalid in 'privateLAN.address=0.0.0.0' 'privateLAN.address=::' 'privateLAN.address=192.168.1.999' \
        'privateLAN.allowedCIDRs[0]=0.0.0.0/0' 'privateLAN.allowedCIDRs[0]=192.168.0.0/8' \
        'privateLAN.httpsPort=443' 'privateLAN.managementHostname=apps.home.arpa' \
        'privateLAN.managementHostname=platform.apps.home.arpa'; do
        flag=--set-string
        if [[ "$invalid" == privateLAN.httpsPort=* ]]; then flag=--set; fi
        if "$PLATFORM_HELM" template platform "$platform_chart" --set image.tag=dev "${lan_options[@]}" "$flag" "$invalid" >/dev/null 2>&1; then
            printf 'Expected private listener validation to refuse %s.\n' "$invalid" >&2; exit 1
        fi
    done
    printf 'Private LAN chart render and invalid listener/source policy checks passed.\n'
fi


python3 "$PLATFORM_ROOT/tests/checks/home.py" "$PLATFORM_HELM"
