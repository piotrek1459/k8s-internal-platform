<script lang="ts">
 import { onMount } from 'svelte';
 import { getNetwork, updateNetwork, ApiError } from '$lib/api.js';
 import type { NetworkState } from '$lib/types.js';
 let network = $state<NetworkState | null>(null);
 let management = $state('');
 let editVersion = $state('');
 let applications = $state('');
 let error = $state('');
 let refreshError = $state('');
 let message = $state('');
 let saving = $state(false);
 let stale = $state(false);
 async function load(initial = false) {
  try {
   network = await getNetwork();
   const observed = Date.parse(network.status.observedAt ?? '');
   const age = Date.now() - observed;
   stale = !Number.isFinite(observed) || age > 30000 || age < -5000;
   refreshError = '';
   if (initial) { error = ''; editVersion = network.policy.version; management = network.policy.managementCIDRs.join('\n'); applications = network.policy.applicationCIDRs.join('\n'); }
  } catch (e) { stale = true; refreshError = e instanceof ApiError && e.status === 404 ? 'Installer-managed home networking is not configured on this installation.' : e instanceof Error ? e.message : 'Network status is unavailable.'; }
 }
 onMount(() => {
  load(true);
  const timer = setInterval(() => load(), 5000);
  return () => clearInterval(timer);
 });
 async function save() {
  if (!network) return;
  saving = true; error = ''; message = '';
  try {
   const policy = await updateNetwork({ version: editVersion, managementCIDRs: management.split(/\s+/).filter(Boolean), applicationCIDRs: applications.split(/\s+/).filter(Boolean) });
   network = { ...network, policy };
 editVersion = policy.version;
   message = 'Policy saved. Waiting for the gateway to confirm the new configuration.';
  } catch (e) { error = e instanceof Error ? e.message : 'Policy update failed.'; }
  finally { saving = false; }
 }
</script>

<h1 class="text-2xl font-semibold mb-5">Network</h1>
{#if error || refreshError}<p role="alert" class="p-3 mb-4 bg-red-50 text-red-800 rounded">{error || refreshError}</p>{/if}
{#if network}
 <div class="max-w-3xl space-y-6">
  <section class="bg-white border rounded p-5 space-y-2">
   <h2 class="text-lg font-medium">Connection</h2>
   <p>Management: <a class="text-blue-700 underline" href={network.managementURL}>{network.managementURL}</a></p>
   <p>Profile: {network.configuration.profile}. Interface: {network.configuration.interface}. Subnet: {network.configuration.subnet}.</p>
   {#if network.configuration.profile === 'home-http'}
    <p class="text-amber-900">HTTP connections are unencrypted on the permitted LAN, including administrator passwords and sessions.</p>
   {:else}
    <p>HTTPS encrypts connections. <a class="text-blue-700 underline" href="/connect">Connect another device</a> using the public CA and trusted installer fingerprint.</p>
   {/if}
   <p>App names use local discovery. Compatible clients and working multicast on the same local link are required. Guest isolation and routed VLANs may prevent access.</p>
  </section>
  <section class="bg-white border rounded p-5 space-y-2">
   <h2 class="text-lg font-medium">Host integration</h2>
   <p>State: {stale ? 'Status unavailable or stale' : network.status.state}.</p>
   {#if network.status.error}<p role="status">Reported problem: {network.status.error.replaceAll('_', ' ')}.</p>{/if}
   <p>Gateway policy: {!stale && network.status.appliedVersion === network.policy.version ? 'Confirmed by gateway' : 'Waiting for confirmation'}.</p>
   {#if network.status.certificate}<p>Server certificate expires: {network.status.certificate.expiresAt}.</p>{/if}
   <p>Host checks confirm publication and gateway state. They do not prove that every client can resolve or open an app URL.</p>
   <ul class="text-sm space-y-1">
    {#each Object.entries(network.status.names ?? {}) as [host, value]}
     <li><code>{host}</code>: {stale ? 'stale' : value.state}</li>
    {/each}
   </ul>
  </section>
  <form onsubmit={(e) => { e.preventDefault(); save(); }} class="bg-white border rounded p-5 space-y-4">
   <h2 class="text-lg font-medium">Access policies</h2>
   {#if network.policy.version !== editVersion}<p role="status">The saved policy changed. Reload it before applying edits.</p>{/if}
   <button type="button" onclick={() => load(true)} class="text-blue-700 underline">Reload saved policy</button>
   <p>Use one IPv4 CIDR per line within the installation subnet. Management requires administrator login. Application visitors use the application’s own authentication.</p>
   <label class="block">Management networks<textarea class="block w-full border rounded p-2 mt-1 font-mono" rows="3" bind:value={management}></textarea></label>
   <label class="block">Application networks<textarea class="block w-full border rounded p-2 mt-1 font-mono" rows="3" bind:value={applications}></textarea></label>
   <p>Changes that exclude the current administrator are refused. Profile and address migration require an explicit supported installer procedure.</p>
   <button disabled={saving} class="px-4 py-2 bg-blue-600 text-white rounded disabled:opacity-50">{saving ? 'Saving…' : 'Save access policies'}</button>
   {#if message}<p role="status">{message}</p>{/if}
  </form>
 </div>
{/if}
