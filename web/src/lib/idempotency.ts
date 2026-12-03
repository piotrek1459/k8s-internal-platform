// getRandomValues is available on ordinary HTTP origins; randomUUID is not.
export function newRequestKey(): string {
 const bytes = new Uint8Array(16);
 globalThis.crypto.getRandomValues(bytes);
 return Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
}
