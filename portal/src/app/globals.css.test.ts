import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

/**
 * Cascade contract between the built-in theme styles and admin/agent Custom
 * CSS. jsdom does not implement cascade layers, so this checks the
 * stylesheet's source instead of computed styles.
 *
 * - Cascade layers are compared before specificity: an unlayered rule beats
 *   every rule in `@layer utilities`, even a `:where(...)` rule with
 *   specificity 0,0,0. So the built-in card/button styles still override the
 *   components' Tailwind utilities (`border`, `shadow`, `bg-primary`).
 * - Among unlayered rules specificity decides: `:where(...)` is 0,0,0, so an
 *   admin's `[data-edgeos-part="card"]` (0,1,0) beats the built-in style with
 *   no `!important` and regardless of source order.
 */
const css = readFileSync(join(__dirname, "globals.css"), "utf8")

/** Strips comments and returns the top-level (unlayered) rule preludes. */
function topLevelSelectors(source: string): string[] {
  const code = source.replace(/\/\*[\s\S]*?\*\//g, "")
  const selectors: string[] = []
  let depth = 0
  let buffer = ""
  for (const char of code) {
    if (char === "{") {
      if (depth === 0) selectors.push(buffer.trim())
      depth += 1
      buffer = ""
    } else if (char === "}") {
      depth -= 1
      buffer = ""
    } else if (char === ";" && depth === 0) {
      buffer = ""
    } else {
      buffer += char
    }
  }
  return selectors
}

const selectors = topLevelSelectors(css)

describe("globals.css theme style specificity", () => {
  const builtIn = selectors.filter(
    (selector) =>
      selector.includes("[data-card-style=") ||
      selector.includes("[data-button-style="),
  )

  it("ships every card and button style", () => {
    for (const style of [
      "flat",
      "bordered",
      "elevated",
      "glass",
      "brutalist",
    ]) {
      expect(builtIn).toContain(
        `:where([data-card-style="${style}"] .portal-theme-card)`,
      )
    }
    for (const style of ["soft", "outline", "gradient"]) {
      expect(builtIn).toContain(
        `:where([data-button-style="${style}"] .portal-btn-primary)`,
      )
      expect(builtIn).toContain(
        `:where([data-button-style="${style}"] .portal-btn-primary:hover)`,
      )
    }
  })

  it("wraps every built-in style selector in :where() (zero specificity)", () => {
    expect(builtIn.length).toBeGreaterThan(0)
    for (const selector of builtIn) {
      expect(selector).toMatch(/^:where\(.*\)$/)
    }
  })

  it("keeps the built-in styles unlayered so they beat Tailwind utilities", () => {
    // Only unlayered rules are top-level; a layered copy would sit inside an
    // `@layer` block and not be collected here.
    // 5 card styles + 3×2 button styles + 2 notched-ticket shadows.
    expect(builtIn).toHaveLength(13)
  })

  it("redraws the elevated and brutalist card shadow on notched tickets", () => {
    for (const style of ["elevated", "brutalist"]) {
      expect(builtIn).toContain(
        `:where([data-card-style="${style}"] .portal-ticket-shadow[data-notched])`,
      )
    }
  })
})

describe("globals.css portal chrome colour", () => {
  it("keeps `.portal-chrome` out of the unlayered cascade", () => {
    // Unlayered, its `color` beat `text-sidebar-foreground` and
    // `text-popover-foreground` on the same element, so sidebar items
    // rendered in the body ink on dark sidebars.
    expect(selectors).not.toContain(".portal-chrome")
    expect(css).toMatch(
      /@layer base\s*\{\s*\.portal-chrome\s*\{\s*color:\s*var\(--foreground\);\s*\}\s*\}/,
    )
  })
})
