import { readdirSync, readFileSync, statSync } from "node:fs"
import { join, relative } from "node:path"
import { EDGEOS_CSS_HOOKS } from "@edgeos/shared-theme"
import { describe, expect, it } from "vitest"

/**
 * Every hook in the shared catalog (shown in the Studio and handed to Ask
 * EdgeOS) must exist both in the live portal and in the Studio preview, or
 * Custom CSS that targets it silently does nothing on one side.
 */
const SRC = join(__dirname, "..")
const STUDIO_PREVIEW = join(SRC, "app", "studio-preview")

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const path = join(dir, entry)
    if (statSync(path).isDirectory()) return sourceFiles(path)
    return /\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry) ? [path] : []
  })
}

const files = sourceFiles(SRC).map((path) => ({
  path: relative(SRC, path),
  studio: path.startsWith(STUDIO_PREVIEW),
  source: readFileSync(path, "utf8"),
}))

/** Shared UI primitives render in both the live portal and the preview. */
const SHARED = new Set([
  "components/ui/card.tsx",
  "components/ui/button.tsx",
  "components/ui/input.tsx",
  "components/ThemeBackgroundLayer.tsx",
  "components/PortalFooter.tsx",
])

function partName(selector: string): string {
  const match = /^\[data-edgeos-part="([a-z-]+)"\]$/.exec(selector)
  if (!match) throw new Error(`Unexpected hook selector ${selector}`)
  return match[1]
}

function usesPart(source: string, part: string): boolean {
  // `data-edgeos-part="x"` or a conditional `data-edgeos-part={… "x" …}`.
  return new RegExp(`data-edgeos-part=(?:"${part}"|\\{[^}]*"${part}")`).test(
    source,
  )
}

describe("EDGEOS_CSS_HOOKS", () => {
  const parts = EDGEOS_CSS_HOOKS.map((hook) => partName(hook.selector))

  it.each(parts)("renders %s in the live portal", (part) => {
    const live = files.filter(
      (file) => !file.studio && usesPart(file.source, part),
    )
    expect(live.map((file) => file.path)).not.toEqual([])
  })

  it.each(parts)("renders %s in the Studio preview", (part) => {
    const preview = files.filter(
      (file) =>
        (file.studio || SHARED.has(file.path)) && usesPart(file.source, part),
    )
    expect(preview.map((file) => file.path)).not.toEqual([])
  })

  it("includes the hooks added for checkout, navigation, sidebar and typography", () => {
    expect(parts).toEqual(
      expect.arrayContaining([
        "nav-item",
        "page-title",
        "eyebrow",
        "input",
        "footer",
        "checkout-page",
        "checkout-step",
        "checkout-step-pill",
        "checkout-step-header",
        "checkout-watermark",
        "checkout-card",
        "checkout-cta",
        "checkout-back",
        "sidebar-header",
        "sidebar-footer",
      ]),
    )
  })
})
