<script lang="ts">
 import { onMount } from 'svelte';
 import { getConnection } from '$lib/api.js';
 import type { ConnectionInfo } from '$lib/types.js';
 let connection = $state<ConnectionInfo | null>(null);
 let error = $state('');
 let testing = $state(false);
 let verified = $state(false);
 onMount(async () => {
  try { connection = await getConnection(); } catch { error = 'Connection information is unavailable. Check the installer address.'; }
 });
 async function verify() {
  if (!connection) return;
  testing = true; error = ''; verified = false;
  try {
   const response = await fetch(new URL('/api/v1/connection', connection.managementURL), { credentials: 'omit', signal: AbortSignal.timeout(10000) });
   if (!response.ok) throw new Error();
   const value: ConnectionInfo = await response.json();
   if (value.caFingerprint !== connection.caFingerprint || value.managementURL !== connection.managementURL) throw new Error();
   verified = true;
  } catch { error = 'The secure connection could not be verified. Check certificate trust and local name resolution, then retry.'; }
  finally { testing = false; }
 }
</script>

<div class="w-full max-w-2xl p-8 space-y-5">
 <h1 class="text-2xl font-semibold">Connect this device</h1>
 {#if error}<p role="alert" class="p-3 bg-red-50 text-red-800 rounded">{error}</p>{/if}
 {#if connection?.profile === 'home-https'}
  <p>The platform uses a private certificate authority. Trust its public certificate once on this device to use secure administration and local apps.</p>
  <ol class="list-decimal pl-5 space-y-3">
   <li>Compare this CA fingerprint with the installer’s trusted terminal output or an already trusted administrator device. This page alone does not establish its authenticity.
    <code class="block text-xs break-all mt-2">{connection.caFingerprint?.match(/.{1,2}/g)?.join(':').toUpperCase()}</code>
   </li>
   <li><a href="/ca.crt" class="text-blue-700 underline">Download the public CA certificate</a>. Private keys are never downloaded.</li>
   <li>On a Mac, import it into the login keychain in Keychain Access. Open the certificate, expand Trust and set Secure Sockets Layer (SSL) to Always Trust. Confirm the change and restart the browser if necessary. Other devices use their operating system or browser’s certificate trust settings.</li>
   <li>Check the secure connection below. The device must support local name resolution and share the permitted LAN; isolated guest networks may block it.</li>
  </ol>
  <button onclick={verify} disabled={testing} class="px-4 py-2 bg-blue-600 text-white rounded disabled:opacity-50">{testing ? 'Checking…' : 'Test secure connection'}</button>
  {#if verified}
   <p role="status" class="text-green-800">Secure connection verified from this browser.</p>
   <a class="block text-blue-700 underline" href={new URL('/setup', connection.managementURL).href}>Continue to platform</a>
  {/if}
 {:else if connection}
  <p>This installation does not require private CA enrollment.</p>
  <a href="/" class="text-blue-700 underline">Open platform</a>
 {:else}
  <p>Loading connection information…</p>
 {/if}
</div>
