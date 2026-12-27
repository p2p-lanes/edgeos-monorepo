import type {
  CheckoutShell,
  CheckoutSkin,
  ContentWidth,
  HeroImageFit,
  LoginLayout,
  PortalShellLayout,
  ThemeDensity,
} from "@edgeos/shared-theme"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { cn } from "@/lib/utils"
import { hasSectionOverride, resetSectionInLayer } from "../themeHelpers"
import type { StudioInspectorContext } from "../types"
import { SectionHeader } from "./SectionHeader"

const PORTAL_SHELLS: {
  value: PortalShellLayout
  label: string
  hint: string
}[] = [
  { value: "sidebar", label: "Classic Sidebar", hint: "Anchored left rail" },
  {
    value: "floating_sidebar",
    label: "Floating Sidebar",
    hint: "Detached card rail",
  },
  { value: "icon_rail", label: "Icon Rail", hint: "Compact icon strip" },
]

const CONTENT_WIDTHS: {
  value: ContentWidth
  label: string
  hint: string
}[] = [
  { value: "focused", label: "Focused", hint: "768px" },
  { value: "standard", label: "Standard", hint: "1024px" },
  { value: "wide", label: "Wide", hint: "1280px" },
]

const DENSITIES: { value: ThemeDensity; label: string }[] = [
  { value: "compact", label: "Compact" },
  { value: "comfortable", label: "Comfortable" },
  { value: "airy", label: "Airy" },
]

const HERO_IMAGE_FITS: { value: HeroImageFit; label: string; hint: string }[] =
  [
    { value: "cover", label: "Cover", hint: "Fill and crop" },
    { value: "contain", label: "Fit", hint: "Show it whole" },
    { value: "hidden", label: "Hide", hint: "Text spans card" },
  ]

const LOGIN_LAYOUTS: { value: LoginLayout; label: string; hint: string }[] = [
  { value: "split", label: "Split 50/50", hint: "Media + auth card" },
  { value: "centered", label: "Centered Card", hint: "Full-bleed backdrop" },
  { value: "minimal", label: "Minimal", hint: "Clean typographic focus" },
]

function ShellWireframe({ shell }: { shell: PortalShellLayout }) {
  if (shell === "top_nav") {
    return (
      <div className="flex h-10 w-full flex-col gap-1 rounded border bg-muted/40 p-1">
        <div className="h-2 w-full rounded-xs bg-foreground/30" />
        <div className="flex-1 rounded-xs bg-background" />
      </div>
    )
  }
  if (shell === "floating_sidebar") {
    return (
      <div className="flex h-10 w-full gap-1.5 rounded border bg-muted/40 p-1">
        <div className="w-4 rounded-xs border bg-foreground/20 shadow-xs" />
        <div className="flex-1 rounded-xs bg-background" />
      </div>
    )
  }
  if (shell === "icon_rail") {
    return (
      <div className="flex h-10 w-full gap-1 rounded border bg-muted/40 p-0.5">
        <div className="flex w-2.5 flex-col items-center gap-0.5 rounded-xs bg-foreground/25 py-1">
          <span className="h-1 w-1 rounded-full bg-background" />
          <span className="h-1 w-1 rounded-full bg-background/70" />
          <span className="h-1 w-1 rounded-full bg-background/70" />
        </div>
        <div className="flex-1 rounded-xs bg-background" />
      </div>
    )
  }
  return (
    <div className="flex h-10 w-full gap-1 rounded border bg-muted/40 p-0.5">
      <div className="w-4 rounded-xs bg-foreground/25" />
      <div className="flex-1 rounded-xs bg-background" />
    </div>
  )
}

export function LayoutSubPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const currentShell: PortalShellLayout =
    effective.layout?.portal_shell ?? "sidebar"
  const currentWidth: ContentWidth =
    effective.layout?.content_width ?? "standard"
  const currentDensity: ThemeDensity = effective.shape?.density ?? "comfortable"
  const currentHeroImageFit: HeroImageFit =
    effective.layout?.hero_image_fit ?? "cover"
  const heroImageFitOverridden = draft.layout?.hero_image_fit != null
  const currentLoginLayout: LoginLayout =
    effective.layout?.login_layout ?? "split"
  const currentCheckoutShell: CheckoutShell =
    effective.checkout_shell ?? "scrolly"
  const currentCheckoutSkin: CheckoutSkin = effective.checkout_skin ?? "default"

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Layout & Structure"
        description="Configure navigation chrome, spacing density, login, and checkout flow."
        hasOverride={hasSectionOverride(draft, "layout")}
        onReset={() => onChange((prev) => resetSectionInLayer(prev, "layout"))}
      />

      {/* Portal Shell */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Portal Shell</Label>
        <div className="grid grid-cols-2 gap-2">
          {PORTAL_SHELLS.map((option) => {
            const active = currentShell === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => ({
                    ...prev,
                    layout: {
                      ...(prev.layout ?? {}),
                      portal_shell: option.value,
                    },
                  }))
                }
                className={cn(
                  "flex min-w-0 flex-col gap-1.5 overflow-hidden rounded-lg border p-2 text-left transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <ShellWireframe shell={option.value} />
                <div className="min-w-0">
                  <div className="truncate text-[11px] font-medium leading-tight">
                    {option.label}
                  </div>
                  <div className="text-[10px] text-muted-foreground">
                    {option.hint}
                  </div>
                </div>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Content Width */}
      <div className="space-y-1.5">
        <Label className="text-xs font-medium">Content Width</Label>
        <div className="grid grid-cols-3 gap-1.5">
          {CONTENT_WIDTHS.map((option) => {
            const active = currentWidth === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => ({
                    ...prev,
                    layout: {
                      ...(prev.layout ?? {}),
                      content_width: option.value,
                    },
                  }))
                }
                className={cn(
                  "flex min-w-0 flex-col items-center overflow-hidden rounded-md border px-1 py-2 text-center transition-colors",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <span className="w-full truncate text-xs font-medium">
                  {option.label}
                </span>
                <span className="w-full truncate font-mono text-[10px] text-muted-foreground">
                  {option.hint}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      {/* Density */}
      <div className="space-y-1.5">
        <Label className="text-xs font-medium">Density</Label>
        <div className="grid grid-cols-3 gap-1 rounded-md border bg-muted/30 p-0.5">
          {DENSITIES.map((option) => (
            <button
              key={option.value}
              type="button"
              aria-pressed={currentDensity === option.value}
              onClick={() =>
                onChange((prev) => ({
                  ...prev,
                  shape: {
                    ...(prev.shape ?? {}),
                    density: option.value,
                  },
                }))
              }
              className={cn(
                "h-7 min-w-0 truncate rounded-sm px-1 text-xs font-medium transition-colors",
                currentDensity === option.value
                  ? "bg-background text-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>

      <Separator />

      {/* Hero Image */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <Label className="text-xs font-medium">Hero Image</Label>
          {heroImageFitOverridden && (
            <button
              type="button"
              className="text-[10px] text-muted-foreground hover:text-foreground"
              onClick={() =>
                onChange((prev) => {
                  const { hero_image_fit: _, ...layout } = prev.layout ?? {}
                  return { ...prev, layout }
                })
              }
            >
              Reset
            </button>
          )}
        </div>
        <p className="text-[10px] text-muted-foreground">
          How the gathering image beside the Portal Home card renders.
        </p>
        <div className="grid grid-cols-3 gap-1.5">
          {HERO_IMAGE_FITS.map((option) => {
            const active = currentHeroImageFit === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => ({
                    ...prev,
                    layout: {
                      ...(prev.layout ?? {}),
                      hero_image_fit: option.value,
                    },
                  }))
                }
                className={cn(
                  "flex min-w-0 flex-col items-center overflow-hidden rounded-md border px-1 py-2 text-center transition-colors",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <span className="w-full truncate text-xs font-medium">
                  {option.label}
                </span>
                <span className="w-full truncate text-[10px] text-muted-foreground">
                  {option.hint}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Login Layout */}
      <div className="space-y-1.5">
        <Label className="text-xs font-medium">Login Layout</Label>
        <div className="grid grid-cols-1 gap-1.5 @[340px]:grid-cols-3">
          {LOGIN_LAYOUTS.map((option) => {
            const active = currentLoginLayout === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => ({
                    ...prev,
                    layout: {
                      ...(prev.layout ?? {}),
                      login_layout: option.value,
                    },
                  }))
                }
                className={cn(
                  "flex min-w-0 flex-col overflow-hidden rounded-md border p-2 text-left transition-colors",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <span className="truncate text-[11px] font-medium">
                  {option.label}
                </span>
                <span className="text-[10px] text-muted-foreground">
                  {option.hint}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Checkout Shell & Skin */}
      <div className="grid grid-cols-1 gap-3 @[360px]:grid-cols-2">
        <div className="min-w-0 space-y-1.5">
          <Label className="text-xs font-medium">Checkout Shell</Label>
          <div className="grid grid-cols-2 gap-1 rounded-md border bg-muted/30 p-0.5">
            {(["scrolly", "stepper"] as const).map((shell) => (
              <button
                key={shell}
                type="button"
                aria-pressed={currentCheckoutShell === shell}
                onClick={() =>
                  onChange((prev) => ({ ...prev, checkout_shell: shell }))
                }
                className={cn(
                  "h-7 min-w-0 truncate rounded-sm px-1 text-xs font-medium capitalize transition-colors",
                  currentCheckoutShell === shell
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {shell}
              </button>
            ))}
          </div>
        </div>

        <div className="min-w-0 space-y-1.5">
          <Label className="text-xs font-medium">Checkout Skin</Label>
          <div className="grid grid-cols-2 gap-1 rounded-md border bg-muted/30 p-0.5">
            {(["default", "amanita"] as const).map((skin) => (
              <button
                key={skin}
                type="button"
                aria-pressed={currentCheckoutSkin === skin}
                onClick={() =>
                  onChange((prev) => ({ ...prev, checkout_skin: skin }))
                }
                className={cn(
                  "h-7 min-w-0 truncate rounded-sm px-1 text-xs font-medium capitalize transition-colors",
                  currentCheckoutSkin === skin
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {skin}
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
