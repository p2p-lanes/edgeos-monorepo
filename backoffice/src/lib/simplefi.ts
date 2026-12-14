export function normalizeSimpleFiApiKey(value: string): string {
  return value
    .trim()
    .replace(/^Bearer\s+/i, "")
    .trim()
}

export const SIMPLEFI_WEBHOOK_PUBLIC_KEY_LABEL = "SimpleFi webhook public key"
export const SIMPLEFI_WEBHOOK_PUBLIC_KEY_PLACEHOLDER = "sfwhpk_…"

/**
 * `sfwhpk_` and the unpadded base64url of a 32-byte Ed25519 key. The server
 * is the one that rejects anything else; this only warns while typing.
 */
export function looksLikeSimpleFiWebhookPublicKey(value: string): boolean {
  return /^sfwhpk_[A-Za-z0-9_-]{43}$/.test(value.trim())
}
