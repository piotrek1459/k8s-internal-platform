<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { ApiError, createMachineToken, listApps, listMachineTokens, revokeMachineToken } from '$lib/api.js';
	import type { ApplicationSummary, MachineScope, MachineToken } from '$lib/types.js';

	let items = $state<MachineToken[]>([]);
	let apps = $state<ApplicationSummary[]>([]);
	let enabled = $state(false);
	let loading = $state(true);
	let busy = $state(false);
	let error = $state('');
	let showForm = $state(false);
	let label = $state('');
	let applicationId = $state('');
	let scope = $state<MachineScope>('read');
	let lifetimeHours = $state(24);
	let issued = $state<{ token: MachineToken; value: string } | null>(null);
	let now = $state(Date.now());

	onMount(() => {
		void load();
		const clock = setInterval(() => now = Date.now(), 30000);
		return () => clearInterval(clock);
	});

	function report(e: unknown) {
		if (e instanceof ApiError && e.status === 401) {
			issued = null;
			void goto('/login');
			return;
		}
		error = e instanceof ApiError ? e.message : 'The request could not be completed. Refresh the list before retrying.';
	}

	async function load() {
		error = '';
		loading = true;
		try {
			const result = await listMachineTokens();
			items = result.items;
			enabled = result.enabled;
			const all: ApplicationSummary[] = [];
			while (enabled) {
				const page = await listApps(100, all.length);
				all.push(...page.items);
				if (page.items.length < 100) break;
			}
			apps = all;
		} catch (e) {
			report(e);
		} finally {
			loading = false;
		}
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		error = '';
		try {
			issued = await createMachineToken({ label: label.trim(), applicationId, scope, lifetimeHours });
			items = [issued.token, ...items];
			showForm = false;
			label = applicationId = '';
			scope = 'read';
			lifetimeHours = 24;
		} catch (e) {
			report(e);
		} finally {
			busy = false;
		}
	}

	async function revoke(token: MachineToken) {
		if (busy || !confirm('Revoke “' + token.label + '”? Accepted deployments will continue.')) return;
		busy = true;
		error = '';
		if (token.id === issued?.token.id) issued = null;
		try {
			await revokeMachineToken(token.id);
			await load();
		} catch (e) {
			report(e);
		} finally {
			busy = false;
		}
	}
</script>

<svelte:window onpagehide={() => issued = null} />

<div class="max-w-4xl text-sm text-gray-700">
	<div class="flex flex-wrap justify-between gap-3 items-center mb-2">
		<h1 class="text-xl font-semibold text-gray-900">Machine tokens</h1>
		{#if enabled && !showForm && !issued}
			<button class="primary" disabled={busy || loading || !apps.length} onclick={() => showForm = true}>Create token</button>
		{/if}
	</div>
	<p class="text-gray-500 mb-6">Grant a private automation client access to one application. Use a separate token for each client.</p>

	{#if error}
		<div role="alert" class="rounded border border-red-200 bg-red-50 text-red-800 p-3 mb-4">
			{error} <button class="underline" onclick={load}>Refresh</button>
		</div>
	{/if}
	{#if issued}
		<section class="mb-5 p-5 rounded border border-amber-300 bg-amber-50">
			<h2 class="font-semibold text-gray-900">Save this token now</h2>
			<p class="my-2">Copy the value into the client's secret store. It cannot be shown again. If it is lost, revoke it and create another.</p>
			<label for="machine-value" class="sr-only">New machine token</label>
			<input id="machine-value" type="text" readonly autocomplete="off" spellcheck="false"
				value={issued.value} onfocus={(e) => e.currentTarget.select()} class="font-mono text-xs w-full" />
			<button class="primary mt-3" onclick={() => issued = null}>I've saved the token</button>
		</section>
	{/if}

	{#if showForm}
		<form onsubmit={create} class="p-5 rounded bg-white border border-gray-200 mb-5">
			<h2 class="font-semibold text-gray-900 mb-4">New machine token</h2>
			<div class="grid gap-4 sm:grid-cols-2">
				<div>
					<label for="machine-label">Label</label>
					<input id="machine-label" type="text" bind:value={label} placeholder="Release pipeline" required maxlength="64"
						pattern="[A-Za-z0-9][A-Za-z0-9 ._\-]*" title="Start with a letter or digit. Spaces, dots, underscores and dashes are allowed." />
				</div>
				<div>
					<label for="machine-application">Application</label>
					<select id="machine-application" bind:value={applicationId} required>
						<option value="" disabled>Select an application</option>
						{#each apps as app}<option value={app.id}>{app.name}</option>{/each}
					</select>
				</div>
				<div>
					<label for="machine-scope">Access</label>
					<select id="machine-scope" bind:value={scope}>
						<option value="read">Read status</option>
						<option value="deploy">Read status and deploy</option>
					</select>
				</div>
				<div>
					<label for="machine-lifetime">Expires in</label>
					<select id="machine-lifetime" bind:value={lifetimeHours}>
						<option value={1}>1 hour</option>
						<option value={24}>1 day</option>
						<option value={168}>7 days</option>
						<option value={720}>30 days</option>
						<option value={2160}>90 days</option>
					</select>
				</div>
			</div>
			{#if scope === 'deploy'}
				<p class="text-amber-900 bg-amber-50 rounded p-3 mt-4">Deployment replaces the image by digest in the current repository. New code can access this application's data and Secrets. Grant this permission only to a trusted publisher.</p>
			{:else}
				<p class="mt-4 text-gray-500">The client can read the application version and operation progress. It cannot change the application.</p>
			{/if}
			<div class="flex gap-4 mt-4">
				<button type="submit" class="primary" disabled={busy}>{busy ? 'Creating…' : 'Generate token'}</button>
				<button type="button" disabled={busy} onclick={() => showForm = false}>Cancel</button>
			</div>
		</form>
	{/if}

	{#if loading}
		<p>Loading tokens…</p>
	{:else if !error}
		{#if !enabled}
			<p class="mb-4">Token creation and use are disabled on home HTTP. Use a private HTTPS installation or an SSH-only installation.</p>
		{:else if !apps.length}
			<p class="mb-4">Deploy an application successfully before creating a token.</p>
		{/if}
		{#if items.length}
			<ul class="divide-y divide-gray-200 rounded bg-white border border-gray-200">
				{#each items as token (token.id)}
					{@const expired = Date.parse(token.expiresAt) <= now}
					<li class="p-4 flex flex-wrap items-start justify-between gap-3">
						<div class="min-w-0">
							<div class="flex items-center flex-wrap gap-2">
								<strong class="font-semibold text-gray-900">{token.label}</strong>
								<span class="text-xs px-2 py-0.5 rounded bg-gray-100">{token.scope === 'deploy' ? 'Read + deploy' : 'Read only'}</span>
								{#if token.revokedAt}<span class="text-red-700 text-xs">Revoked</span>
								{:else if expired}<span class="text-amber-800 text-xs">Expired</span>{/if}
							</div>
							<p class="mt-1 break-all">{apps.find(a => a.id === token.applicationId)?.name ?? token.applicationId} · {token.repository}</p>
							<p class="mt-1 text-xs text-gray-500 break-all">{token.applicationId} · {token.id}</p>
							<p class="mt-1 text-xs text-gray-500">{token.revokedAt ? 'Revoked' : expired ? 'Expired' : 'Expires'} {new Date(token.revokedAt ?? token.expiresAt).toLocaleString()}</p>
						</div>
						{#if !token.revokedAt}
							<button disabled={busy} class="text-red-700 hover:underline" onclick={() => revoke(token)}>Revoke</button>
						{/if}
					</li>
				{/each}
			</ul>
		{:else}
			<p class="border border-dashed border-gray-300 p-6 text-center rounded text-gray-500">No machine tokens have been issued.</p>
		{/if}
	{/if}
</div>

<style>
	.primary { background: #1d4ed8; color: white; border-radius: 0.3rem; padding: 0.45rem 0.95rem; font-weight: 500; }
	.primary:hover { background: #1e40af; }
	button:disabled { opacity: 0.5; cursor: not-allowed; }
	input, select { display: block; width: 100%; background: white; padding: 0.5rem; border: 1px solid #d1d5db; border-radius: 0.3rem; margin-top: 0.25rem; }
</style>
