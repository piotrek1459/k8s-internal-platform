# Home-network native acceptance and operator recovery

Run against the exact published assets on the dedicated Pi. The
[v0.1.15 native record](../experiments/2026-12-07-v0.1.15-home-native.md)
accepts first-attempt fresh HTTP/HTTPS installation and normal Mac browser,
reinstall/reboot retention with no separate source host preparation. The v0.1.14
failed first attempt and conditional fault-injection results remain historical.
The remaining manual checklist was accepted in the
[2026-12-08 administrator record](../experiments/2026-12-08-home-onboarding-acceptance.md).
Containerized E2E cannot establish physical multicast, Mac trust UI, systemd or boot.

## Before mutation

Record the release URL, source SHA, installer/checksum/bundle hashes, platform/demo
image identities, Pi model/OS/architecture, interface/subnet and client versions.
Inventory any account/apps/data first. An existing version is not an upgrade path.
A destructive reset, CA replacement or unrelated service removal requires explicit
administrator authorization. Fresh HTTP and HTTPS acceptance require separate
clean installations; changing an installed profile is deliberately refused.

For any later fresh retest, inventory and obtain authorization before an
owned reset. After K3s is stopped/uninstalled, remove only the exact owned
NetworkManager snippet if its bytes/owner match the reviewed installer. Fresh
HTTP/HTTPS testing must demonstrate the **published installer** creates/reloads
that prerequisite; leaving it pre-created would test only an already prepared host.
Preserve physical network profiles and shared SSH/Avahi. Do not copy a source helper
over the published helper and report that as release acceptance.

## Required observations

The checklist is a reusable template for a new run. Completed v0.1.15 native
outcomes and the later administrator acceptance are in the linked dated records.
Unchecked template items here do not reopen completed acceptance.

- [ ] Fresh HTTP installation prints a working private IP URL and protected
  setup instructions; normal Mac browsing needs no SSH tunnel or hosts-file edit.
- [ ] Fresh HTTPS installation starts the owned agent/gateway and prints the
  authentic CA fingerprint. Explicit Mac trust yields warning-free setup/login
  and app access; a second supported client completes its own enrollment.
- [ ] Complete the [UI walkthrough](README.md), recording real HTTP responses,
  image/revision identities and stable URL after update/rollback/scale/restart.
- [ ] With two permitted devices, restrict application CIDRs to one client while
  leaving management permitted. Confirm the excluded client cannot reach apps,
  management still works, and forged forwarded headers do not bypass restrictions.
  Restore the original ranges. Verify self-lockout and stale-edit refusal.
- [ ] Check app-origin management calls/cookies, unknown Host/SNI, direct IP app
  access, exact IPv4 binding and absence of managed AAAA/public listeners.
- [ ] Restart the host agent. Original names/CA/account/apps should return without
  reallocation. Exercise a controlled name conflict from an owned second device;
  record refusal/status and restore only the fixture.
- [ ] Exercise issuer/discovery/control-plane failure and recovery with a retained
  working app. Report failed/expired trust without an HTTP downgrade. Record
  exact-SAN renewal, actual gateway leaf change and unchanged workload identities.
- [ ] Rerun the same installer/version and reboot the host. Record original
  installation/CA/name/account/PVC/history identity and actual app traffic afterward.
- [ ] Delete the owned app through the UI. Its route/names disappear, history
  remains, and unrelated apps/services/discovery entries remain intact.

No unchecked item is waived by a green source pipeline. Keep observed failures,
retry outcomes and exact release identity in the acceptance report; update issue
#16 when reconciling the additional UX release. The original M0–M4 baseline
remains complete; public app exposure is M6 work.

## Bounded operator diagnostics — on the Pi

These commands are for recovery and evidence, not the normal browser workflow.

```bash
sudo systemctl status platform-network.service --no-pager
sudo journalctl -u platform-network.service -n 50 --no-pager
sudo /usr/local/lib/k8s-internal-platform/kubectl \
  --kubeconfig /etc/rancher/k3s/k3s.yaml -n platform-system \
  get configmap platform-home-status -o json
```

The status contains bounded problem codes and public host/certificate information.
Do not export setup.json, the agent/admin kubeconfigs, raw Secrets, CA keys or
unsanitized bootstrap logs. A missing/stale status is not a verified client result.
After correcting an interface/Avahi dependency problem, restart only the owned
service and inspect status again:

```bash
sudo systemctl restart platform-network.service
```

An expired unused setup code can be renewed through the same-version installer
with `--renew-setup`; this is refused after account creation. Lost/expired CA
recovery and profile/address migration require a separate supported procedure.
Do not delete CA files or replace the platform PVC as an ad hoc recovery step.

## Owned cleanup

Application cleanup uses **Delete** in the UI. Preserve this distinction from
host uninstall. If a separately authorized full dedicated-host reset is required,
stop/disable **platform-network.service first**, then follow the reviewed K3s
uninstall/reset procedure for that owned installation. Remove only its reviewed
unit/helper/state/account after data disposition is agreed. Leave shared Avahi,
OS trust and unrelated host services intact. Client CA removal is a separate
explicit change in each client's trust store. No automated host reset is added
by this feature.

The [historical operator guide](operator-v0.1.12.md) retains earlier release-specific
API, failure-injection and Kubernetes commands; it is not the home-profile happy path.
