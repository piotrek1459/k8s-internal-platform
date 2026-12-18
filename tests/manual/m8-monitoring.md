# M8 operator walkthrough · private monitoring

Allow about 10 minutes for the normal workflow. Use an initialized
**v0.2.11 ARM64 home HTTPS** installation with monitoring enabled, the
trusted management URL and the administrator login. Keep both existing
applications running. Only the new disposable app is changed.

## 1. Open two browser tabs

1. Open the regular platform URL, sign in and note the current applications.
   On **Network**, check that the gateway has confirmed the policy.
2. Open a private terminal on the Mac. Replace `user@server.local` with the
   Pi's SSH login. This single command displays the current Grafana login
   and keeps a loopback-only connection open. Keep the output private.
   Platform sign-in and Grafana sign-in use separate accounts.

   ```bash
   ssh -t -o ExitOnForwardFailure=yes -L 127.0.0.1:3000:127.0.0.1:3000 user@server.local \
     'sudo platform-maintenance monitoring credentials && sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml -n observability port-forward --address 127.0.0.1 deployment/grafana 3000:3000'
   ```

3. Wait for the forwarding message. In a second tab open
   [Grafana](http://127.0.0.1:3000/) and sign in with the displayed
   credentials. Open **Dashboards → Platform operations**, select **Last
   15 minutes** and refresh. Record **Ready and desired replicas** and
   **Scrape health**. The latter should be 1. Check CPU, memory and disk.
   Empty operation or alert panels are normal before any recent activity.

If the command fails, check [profile status and troubleshooting](../../observability/private-profile.md).
Keep Grafana private. Do not remove and recreate the profile to troubleshoot
a login. That would erase its history and rotate its credentials.

## 2. Deploy and update one app

Use the following two preloaded images from the
[v0.2.11 release manifest](https://github.com/piotrek1459/k8s-internal-platform/releases/download/v0.2.11/release.json).
For other releases or architectures, obtain `v1` and `v2` from
`targets.<architecture>.images` in that release's manifest.

**Initial image · v1**

```text
platform.local/http-demo@sha256:5dce07c6220b22690295a557096aa3f5c2ad96fa8bc8bf13c29dd9ac5608c4a4
```

**Update image · v2**

```text
platform.local/http-demo@sha256:78284e4aad087e39d93775d3f8949c2f08225f23382a186775e42ae0dfe8c4ab
```

1. In **Applications → New application**, paste v1 and select **Next →**
   directly. Skip **Inspect image** for these digests. The installer
   imported them into K3s and `platform.local` has no remote registry.
2. Choose a new name such as `monitor-demo`. Set port `8080` and
   readiness path `/readyz`. Select **Next →**. Choose **Local network
   (automatic address)**. Leave storage, environment and Secrets empty.
   Review the single replica and select **Deploy** once.
3. Wait for **succeeded** and **Open application**. Address preparation
   can take up to three minutes. The browser should display JSON with
   `"version":"v1"`. Keep this tab open.
4. Refresh Grafana after two or three 15-second scrapes. Ready and desired
   replicas should both increase by one. **Operation summaries** should
   contain `operation action=create outcome=succeeded`.
5. On the app details page choose **Update**, paste v2 and select
   **Apply update**. After success, refresh the original application tab.
   Check for `"version":"v2"` at the same address. Compare **History**
   with **Deployment outcomes**, **Operation duration** and the update
   summary in Grafana. A rate needs observations on both sides of the event.
   The summary must omit application names, request bodies and credentials.

## 3. Check cleanup and record the outcome

1. Delete **only** the application created in step 2. Verify its name in
   the confirmation dialog. Check that the original applications still open.
2. Refresh Grafana after two or three scrapes. Ready and desired replicas
   should return to the initial counts. Look for a successful deletion
   summary. For a missing summary, check platform history and scrape health.
   The log stream is best effort.
3. Sign out of Grafana, press **Ctrl+C** in the forwarding terminal and
   close the private session. Leave monitoring enabled on the Pi.

Record the release, browser, date, initial and final replica counts and
**Pass**, **Fail** or **Not run** for each row in
[issue #55](https://github.com/piotrek1459/k8s-internal-platform/issues/55).
Include sanitized observations for any discrepancy.

| Check | Expected observation |
| --- | --- |
| Access | Private Grafana sign-in, healthy scrape and populated host panels |
| Deployment | One extra Ready replica, v1 and a create summary |
| Update | Same LAN address, v2, successful revision and a bounded update summary |
| Cleanup | Original replica counts and applications, delete summary, tunnel closed |

The [automated Pi record](../experiments/2026-12-18-v0.2.11-native.md)
covers repeated failed updates and alert recovery. This operator check
requires no deliberate outage, resource pressure or deletion of monitoring data.
