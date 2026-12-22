/** `<style>` the root layout renders with the tenant's Custom CSS (SSR). */
export const TENANT_CUSTOM_CSS_ELEMENT_ID = "edgeos-tenant-custom-css"

/** `<style>` ThemeProvider manages with the merged, live Custom CSS. */
export const CUSTOM_CSS_ELEMENT_ID = "edgeos-custom-css"

/**
 * One Custom CSS stylesheet is active at a time. Every mounted ThemeProvider
 * claims the slot with the sanitized CSS of its merged stack; the claim with
 * the highest priority wins (a checkout's local scope, whose stack already
 * includes the tenant and gathering layers, beats the document scope around
 * it), and among equals the latest one. Without this the tenant's CSS ran
 * twice: once from the server-rendered tag and once from the provider.
 *
 * - `inline` claims render their own `<style>` (the local scope ships it in
 *   the server HTML for first paint), so the head copies are both muted.
 * - Otherwise the winner's CSS goes into the single `#edgeos-custom-css`
 *   element, unless it is identical to the server-rendered tenant tag, which
 *   then simply stays active instead of being copied.
 */
export interface CustomCssClaim {
  priority: number
  css: string
  inline: boolean
}

interface Entry extends CustomCssClaim {
  order: number
}

const claims = new Set<Entry>()
let nextOrder = 0
let managedElement: HTMLStyleElement | null = null
/** The tenant tag's own `media`, kept while it is muted (`null` = none). */
let mutedTenantMedia: string | null | undefined

function winningClaim(): Entry | undefined {
  let winner: Entry | undefined
  for (const claim of claims) {
    if (
      !winner ||
      claim.priority > winner.priority ||
      (claim.priority === winner.priority && claim.order > winner.order)
    ) {
      winner = claim
    }
  }
  return winner
}

function setTenantTagMuted(muted: boolean) {
  const tenantTag = document.getElementById(TENANT_CUSTOM_CSS_ELEMENT_ID)
  if (muted) {
    if (!tenantTag || mutedTenantMedia !== undefined) return
    mutedTenantMedia = tenantTag.getAttribute("media")
    tenantTag.setAttribute("media", "not all")
    return
  }
  if (mutedTenantMedia === undefined) return
  if (tenantTag) {
    if (mutedTenantMedia === null) tenantTag.removeAttribute("media")
    else tenantTag.setAttribute("media", mutedTenantMedia)
  }
  mutedTenantMedia = undefined
}

function removeManagedElement() {
  managedElement?.remove()
  managedElement = null
}

function syncCustomCss() {
  const winner = winningClaim()
  if (!winner) {
    removeManagedElement()
    setTenantTagMuted(false)
    return
  }
  if (winner.inline) {
    removeManagedElement()
    setTenantTagMuted(true)
    return
  }
  const tenantTag = document.getElementById(TENANT_CUSTOM_CSS_ELEMENT_ID)
  if (winner.css && tenantTag && tenantTag.textContent === winner.css) {
    removeManagedElement()
    setTenantTagMuted(false)
    return
  }
  setTenantTagMuted(true)
  if (!winner.css) {
    removeManagedElement()
    return
  }
  if (!managedElement) {
    managedElement = document.createElement("style")
    managedElement.id = CUSTOM_CSS_ELEMENT_ID
  }
  if (!managedElement.isConnected) document.head.appendChild(managedElement)
  if (managedElement.textContent !== winner.css) {
    managedElement.textContent = winner.css
  }
}

export interface CustomCssHandle {
  /** Replaces this claim's CSS, rewriting the active element in place. */
  update(css: string): void
  release(): void
}

/** Claims the Custom CSS slot until `release` is called. */
export function claimCustomCss(claim: CustomCssClaim): CustomCssHandle {
  const entry: Entry = { ...claim, order: nextOrder++ }
  claims.add(entry)
  syncCustomCss()
  return {
    update(css) {
      if (entry.css === css || !claims.has(entry)) return
      entry.css = css
      syncCustomCss()
    },
    release() {
      if (!claims.delete(entry)) return
      syncCustomCss()
    },
  }
}
