<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { listVolumes, deleteVolume, ApiError } from '$lib/api.js';
	import type { Volume } from '$lib/types.js';
	let volumes = $state<Volume[]>([]);
	let loading = $state(true);
	let error = $state('');
	let selected = $state<Volume | null>(null);
	let confirmation = $state('');
	let submitting = $state(false);
	let active = true;
	let fetching = false;
	async function load() {
		if (fetching) return;
		fetching = true;
		try {
			const result = await listVolumes();
			if (active) volumes = result.items;
		} catch (e) {
			if (e instanceof ApiError && e.status === 401) goto('/login');
			else if (active) error = e instanceof Error ? e.message : 'Volumes could not be loaded.';
		} finally { loading = false; fetching = false; }
	}
	onMount(() => {
		active = true;
		void load();
		const timer = setInterval(() => { void load(); }, 2000);
		return () => { active = false; clearInterval(timer); };
	});
	async function erase() {
		if (!selected) return;
		submitting = true;
		error = '';
		try {
			await deleteVolume(selected.id, selected.version, confirmation);
			selected = null;
			confirmation = '';
			await load();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Deletion could not be requested.';
			selected = null;
			await load();
		} finally { submitting = false; }
	}
</script>

<h1 class="text-xl font-semibold mb-3">Volumes</h1>
<p class="text-sm text-gray-600 mb-5">Application deletion keeps its database and files. A stopped application still owns its volume. Reuse requires a compatible application image. Requested size is not a hard disk quota.</p>
{#if error}<p role="alert" class="p-3 mb-4 bg-red-50 text-red-700 border rounded">{error}</p>{/if}
{#if loading}<p>Loading…</p>{:else if !volumes.length}<p>No application volumes.</p>{/if}
{#each volumes as volume (volume.id)}
	<section aria-label={volume.id} class="bg-white border rounded p-4 mb-4 text-sm">
		<h2 class="font-semibold font-mono">{volume.id}</h2>
		<p class="my-2">State: <strong>{volume.state}</strong> · {volume.size} at <code>{volume.mountPath}</code> · {volume.storageClass}</p>
		{#if volume.applicationId}
			<p>Attached application: <a class="text-blue-700 underline" href={`/apps/${volume.applicationId}`}>{volume.applicationId}</a></p>
		{:else if volume.state === 'retained'}<p>Detached; data is retained.</p>{/if}
		{#if volume.state === 'deleted'}<p>Data reclamation verified. This history entry is retained.</p>{/if}
		{#if volume.deletionMessage}<p role="status" class="my-2 text-amber-800">{volume.deletionMessage}</p>{/if}
		<details class="my-3">
			<summary class="cursor-pointer text-blue-700">Storage details and history</summary>
			<p class="break-all">Claim: {volume.claimName} · UID: {volume.claimUID || 'not created'}</p>
			<p class="break-all">PV: {volume.pvName || 'not bound'} · UID: {volume.pvUID || 'not bound'}</p>
			<p>Version: {volume.version}. Last observed: {volume.observedAt || 'not observed'}.</p>
			<p>Previous application: {volume.formerApplicationId || 'none'}.</p>
			<p>Application history: {(volume.applicationHistory ?? []).join(', ') || 'none'}.</p>
		</details>
		{#if !volume.applicationId && volume.state === 'retained' && volume.claimUID}
			<a class="text-blue-700 underline mr-5" href={`/apps/new?volume=${encodeURIComponent(volume.id)}`}>Deploy with this volume</a>
		{/if}
		{#if !volume.applicationId && ['retained', 'deletion_blocked'].includes(volume.state)}
			<button class="text-red-700 underline" onclick={() => { selected = { ...volume }; confirmation = ''; error = ''; }}>{volume.state === 'deletion_blocked' ? 'Retry deletion' : 'Delete data'}</button>
		{/if}
	</section>
{/each}
{#if selected}
	<section aria-label="Confirm volume deletion" class="border border-red-300 bg-red-50 p-4 rounded text-sm">
		<h2 class="font-semibold">Permanently delete volume data</h2>
		<p class="my-2">This removes the database and uploaded files in <code>{selected.id}</code>. It cannot be undone. History remains; this is logical reclamation, not forensic secure erasure.</p>
		<label for="volume-confirmation">Type {selected.id} to confirm</label>
		<input id="volume-confirmation" bind:value={confirmation} class="block border rounded px-2 py-1 my-2 w-full" />
		<button disabled={submitting || confirmation !== selected.id} onclick={erase} class="bg-red-700 text-white px-3 py-2 rounded disabled:opacity-50">{submitting ? 'Requesting…' : 'Confirm deletion'}</button>
		<button disabled={submitting} onclick={() => selected = null} class="ml-4 underline">Cancel</button>
	</section>
{/if}
