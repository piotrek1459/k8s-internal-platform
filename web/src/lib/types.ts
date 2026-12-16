// Types mirroring api/openapi.yaml (M2/M3/M4 subset).

export interface SetupStatus {
	setupAvailable: boolean;
 initialized?: boolean;
}

export interface Me {
	administratorId: string;
	sessionExpiresAt: string;
}

export interface SystemInfo {
	version: string;
	architecture: string;
	clusterReachable: boolean;
	capabilities: string[];
	privateNetwork?: PrivateNetwork;
}

export interface ApplicationSummary {
	id: string;
	name: string;
	version: number;
	phase: string;
}

export interface ApplicationList {
	items: ApplicationSummary[];
}

export interface ObservedStatus {
	phase: string;
	desiredReplicas: number;
	readyReplicas: number;
	workloadReady: boolean;
	routeReady: boolean;
	observedAt: string;
	stale: boolean;
}

export interface Application {
	id: string;
	name: string;
	version: number;
	desiredRevision: string;
	lastSuccessfulRevision: string;
	activeOperationId: string;
	access?: { mode: string; hostname?: string; url?: string; discoveryState?: string; revisionId: string };
	status: ObservedStatus;
	storage?: { volumeId: string; size: string; mountPath: string; storageClass: string; claimName: string; claimUID: string; state: string; observedAt: string };
}

export interface OperationEvent {
	at: string;
	stage: string;
	message: string;
}

export interface Operation {
	id: string;
	applicationId: string;
	type: string;
	state: string;
	stage: string;
	recoveryOutcome: string;
	events: OperationEvent[];
}

export interface AcceptResult {
	applicationId: string;
	operationId: string;
	state: string;
	deduplicated: boolean;
}

export interface Secret {
	id: string;
	name: string;
	versions: Array<{ version: number; keys: string[]; createdAt: string }>;
	deleting?: boolean;
}

export interface RegistryCredential {
	id: string;
	label: string;
	registry: string;
	username: string;
}

export interface ImageInspectResult {
	digest: string;
	architectures: string[];
	suggestedPort: number | null;
}

export interface CreateApplicationRequest {
	storage?: { size: string; mountPath: string } | { existingVolumeId: string; mountPath: string };
	name: string;
	image: string;
	registryCredentialId?: string;
	containerPort: number;
	profile: string;
	replicas?: number;
	environment?: Record<string, string>;
	secretRefs?: Array<{ environmentVariable: string; secretId: string; version: number }>;
	resources?: {
		cpuRequest?: string;
		cpuLimit?: string;
		memoryRequest?: string;
		memoryLimit?: string;
	};
	health?: { readinessPath?: string; startupPath?: string };
	exposure: { mode: string; hostname?: string };
}

export interface Volume {
	id: string;
	version: number;
	state: 'reserved' | 'pending' | 'bound' | 'retained' | 'deleting' | 'deletion_blocked' | 'deleted';
	size: string;
	mountPath: string;
	storageClass: string;
	applicationId: string;
	formerApplicationId: string;
	applicationHistory: string[];
	claimName: string;
	claimUID: string;
	pvName: string;
	pvUID: string;
	createdAt: string;
	observedAt: string;
	deletionMessage: string;
}

export interface Revision {
	actor: string;
	id: string;
	number: number;
	result: 'pending' | 'succeeded' | 'failed';
	frozenAt?: string;
	frozenImage?: string;
	createdAt: string;
	spec: {
		storage?: { volumeId: string; size: string; mountPath: string };
		image: string;
		replicas: number;
	};
}

export interface ApplicationLogs {
	pod: string;
	container: string;
	text: string;
	truncated: boolean;
	observedAt: string;
}

export interface ApplicationEvents {
	items: Array<{ at: string; type: string; reason: string; message: string; resource: string; count: number }>;
	truncated: boolean;
	observedAt: string;
}

export interface ApplicationDrift {
	revisionId: string;
	applicationVersion: number;
	operationActive: boolean;
	state: 'in_sync' | 'drifted';
	differences: Array<{ resource: string; field: string; change: string }>;
	observedAt: string;
}

export interface PrivateNetwork {
 managementHostname: string;
 applicationDomain: string;
 httpsPort?: number;
 port?: number;
 profile?: 'home-http' | 'home-https';
 scheme?: 'http' | 'https';
 address?: string;
 subnet?: string;
 interface?: string;
}
export interface ConnectionInfo {
 profile: string;
 managementURL: string;
 encrypted: boolean;
 caURL?: string;
 caFingerprint?: string;
}
export interface NetworkPolicy {
 version: string;
 managementCIDRs: string[];
 applicationCIDRs: string[];
}
export interface NetworkState {
 configuration: PrivateNetwork;
 managementURL: string;
 policy: NetworkPolicy;
 status: {
  state: string;
  observedAt?: string;
  appliedVersion?: string;
  error?: string;
  certificate?: { expiresAt: string; fingerprint: string };
  names?: Record<string, { applicationId: string; ingressUID: string; state: string }>;
 };
}

export type MachineScope = 'read' | 'deploy';

export interface MachineToken {
	id: string;
	label: string;
	applicationId: string;
	repository: string;
	scope: MachineScope;
	issuedBy: string;
	createdAt: string;
	expiresAt: string;
	revokedAt?: string;
}
