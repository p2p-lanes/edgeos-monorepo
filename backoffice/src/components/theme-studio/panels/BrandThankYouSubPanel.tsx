import type { ThemeBranding, ThemeThankYou } from "@edgeos/shared-theme"
import { ImageUpload } from "@/components/ui/image-upload"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { StudioColorField } from "../StudioColorField"
import { hasSectionOverride, resetSectionInLayer } from "../themeHelpers"
import type { StudioInspectorContext } from "../types"
import type { ThemeHistorySetOptions } from "../useThemeHistory"
import { SectionHeader } from "./SectionHeader"

const THANK_YOU_TOKENS = [
  "{first_name}",
  "{amount_total}",
  "{currency}",
] as const

interface NestedThankYou extends ThemeThankYou {
  background?: { color?: string; image_url?: string }
  icon?: { show?: boolean; color?: string }
  cta?: { show?: boolean; label?: string; url?: string }
}

export function BrandThankYouSubPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const draftBrand = draft.branding ?? {}
  const effectiveBrand = effective.branding ?? {}

  const draftTy = (draft.thank_you ?? {}) as NestedThankYou
  const effectiveTy = (effective.thank_you ?? {}) as NestedThankYou

  const tyBgColor =
    draftTy.background?.color ??
    draftTy.background_color ??
    effectiveTy.background?.color ??
    effectiveTy.background_color
  const tyBgImage =
    draftTy.background?.image_url ??
    draftTy.background_image_url ??
    effectiveTy.background?.image_url ??
    effectiveTy.background_image_url
  const tyCtaShow = draftTy.cta?.show ?? effectiveTy.cta?.show ?? true
  const tyCtaLabel =
    draftTy.cta?.label ??
    draftTy.cta_label ??
    effectiveTy.cta?.label ??
    effectiveTy.cta_label ??
    ""
  const tyCtaUrl =
    draftTy.cta?.url ??
    draftTy.cta_url ??
    effectiveTy.cta?.url ??
    effectiveTy.cta_url ??
    ""

  const setBranding = <K extends keyof ThemeBranding>(
    key: K,
    value: ThemeBranding[K] | undefined,
  ) => {
    onChange((prev) => {
      const branding = { ...(prev.branding ?? {}) }
      if (value === undefined || value === "") {
        delete branding[key]
      } else {
        branding[key] = value
      }
      return { ...prev, branding }
    })
  }

  const updateThankYou = (
    updater: (prev: NestedThankYou) => NestedThankYou,
    options?: ThemeHistorySetOptions,
  ) => {
    onChange(
      (prev) => ({
        ...prev,
        thank_you: updater({ ...((prev.thank_you ?? {}) as NestedThankYou) }),
      }),
      options,
    )
  }

  const appendToken = (field: "title" | "description", token: string) => {
    updateThankYou((prev) => {
      const current = prev[field] ?? effectiveTy[field] ?? ""
      const separator = current && !current.endsWith(" ") ? " " : ""
      return { ...prev, [field]: `${current}${separator}${token}` }
    })
  }

  return (
    <div className="space-y-5">
      {/* Branding Section */}
      <div className="space-y-3">
        <SectionHeader
          title="Brand Assets & Copy"
          description="Logos, favicon, and login screen messaging."
          hasOverride={hasSectionOverride(draft, "branding")}
          onReset={() =>
            onChange((prev) => resetSectionInLayer(prev, "branding"))
          }
        />

        <div className="grid grid-cols-1 gap-3 @[320px]:grid-cols-2">
          <div className="min-w-0 space-y-1.5">
            <Label className="text-xs font-medium">Light Mode Logo</Label>
            <ImageUpload
              value={effectiveBrand.logo_light_url ?? null}
              onChange={(url) =>
                setBranding("logo_light_url", url ?? undefined)
              }
              className="min-h-[92px] p-3"
            />
          </div>
          <div className="min-w-0 space-y-1.5">
            <Label className="text-xs font-medium">Dark Mode Logo</Label>
            <ImageUpload
              value={effectiveBrand.logo_dark_url ?? null}
              onChange={(url) => setBranding("logo_dark_url", url ?? undefined)}
              className="min-h-[92px] p-3"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <Label className="text-xs font-medium">Favicon</Label>
          <ImageUpload
            value={effectiveBrand.favicon_url ?? null}
            onChange={(url) => setBranding("favicon_url", url ?? undefined)}
            className="min-h-[80px] p-3"
          />
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="brand-login-headline" className="text-xs font-medium">
            Login Headline
          </Label>
          <Input
            id="brand-login-headline"
            value={draftBrand.login_headline ?? ""}
            placeholder={
              effectiveBrand.login_headline ?? "Welcome to the portal"
            }
            onChange={(e) =>
              setBranding("login_headline", e.target.value || undefined)
            }
            className="h-8 text-xs"
          />
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="brand-login-subtitle" className="text-xs font-medium">
            Login Subtitle
          </Label>
          <Input
            id="brand-login-subtitle"
            value={draftBrand.login_subtitle ?? ""}
            placeholder={
              effectiveBrand.login_subtitle ??
              "Sign in with your email to access passes & schedule."
            }
            onChange={(e) =>
              setBranding("login_subtitle", e.target.value || undefined)
            }
            className="h-8 text-xs"
          />
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="brand-footer-text" className="text-xs font-medium">
            Footer Text
          </Label>
          <Input
            id="brand-footer-text"
            value={draftBrand.footer_text ?? ""}
            placeholder={effectiveBrand.footer_text ?? "Powered by EdgeOS"}
            onChange={(e) =>
              setBranding("footer_text", e.target.value || undefined)
            }
            className="h-8 text-xs"
          />
        </div>
      </div>

      <Separator />

      {/* Thank-You Page Section */}
      <div className="space-y-3">
        <SectionHeader
          title="Thank-You Page"
          description="Customize the post-checkout confirmation screen."
          hasOverride={hasSectionOverride(draft, "thank_you")}
          onReset={() =>
            onChange((prev) => resetSectionInLayer(prev, "thank_you"))
          }
        />

        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <Label htmlFor="ty-title" className="text-xs font-medium">
              Title
            </Label>
            <div className="flex flex-wrap gap-1">
              {THANK_YOU_TOKENS.map((token) => (
                <button
                  key={`title-${token}`}
                  type="button"
                  onClick={() => appendToken("title", token)}
                  className="whitespace-nowrap rounded border bg-muted/50 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  +{token}
                </button>
              ))}
            </div>
          </div>
          <Input
            id="ty-title"
            value={draftTy.title ?? effectiveTy.title ?? ""}
            placeholder="Payment completed, {first_name}!"
            onChange={(e) =>
              updateThankYou((prev) => ({
                ...prev,
                title: e.target.value || undefined,
              }))
            }
            className="h-8 text-xs"
          />
        </div>

        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <Label htmlFor="ty-description" className="text-xs font-medium">
              Description
            </Label>
            <div className="flex flex-wrap gap-1">
              {THANK_YOU_TOKENS.map((token) => (
                <button
                  key={`desc-${token}`}
                  type="button"
                  onClick={() => appendToken("description", token)}
                  className="whitespace-nowrap rounded border bg-muted/50 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  +{token}
                </button>
              ))}
            </div>
          </div>
          <Textarea
            id="ty-description"
            rows={3}
            value={draftTy.description ?? effectiveTy.description ?? ""}
            placeholder="We confirmed {amount_total} {currency} and emailed your pass details."
            onChange={(e) =>
              updateThankYou((prev) => ({
                ...prev,
                description: e.target.value || undefined,
              }))
            }
            className="text-xs"
          />
        </div>

        <StudioColorField
          label="Background Color"
          value={draftTy.background?.color ?? draftTy.background_color}
          fallback={
            tyBgColor ?? effective.colors?.background_color ?? "#ffffff"
          }
          onChange={(color, opts) =>
            updateThankYou(
              (prev) => ({
                ...prev,
                background: { ...(prev.background ?? {}), color },
              }),
              opts,
            )
          }
          onReset={() =>
            updateThankYou((prev) => {
              const bg = { ...(prev.background ?? {}) }
              delete bg.color
              const next = { ...prev, background: bg }
              delete next.background_color
              return next
            })
          }
        />

        <StudioColorField
          label="Text Color"
          value={draftTy.text_color}
          fallback={
            effectiveTy.text_color ??
            effective.colors?.foreground_color ??
            "#18181b"
          }
          onChange={(text_color, opts) =>
            updateThankYou((prev) => ({ ...prev, text_color }), opts)
          }
          onReset={() =>
            updateThankYou((prev) => {
              const next = { ...prev }
              delete next.text_color
              return next
            })
          }
        />

        <StudioColorField
          label="Accent Color"
          value={draftTy.accent_color}
          fallback={
            effectiveTy.accent_color ??
            effective.colors?.primary_color ??
            "#18181b"
          }
          onChange={(accent_color, opts) =>
            updateThankYou((prev) => ({ ...prev, accent_color }), opts)
          }
          onReset={() =>
            updateThankYou((prev) => {
              const next = { ...prev }
              delete next.accent_color
              return next
            })
          }
        />

        <div className="space-y-1.5">
          <Label className="text-xs font-medium">Background Image</Label>
          <ImageUpload
            displayAspect={16 / 9}
            value={tyBgImage ?? null}
            onChange={(url) =>
              updateThankYou((prev) => ({
                ...prev,
                background: {
                  ...(prev.background ?? {}),
                  image_url: url ?? undefined,
                },
              }))
            }
          />
        </div>

        <div className="flex items-center justify-between gap-2 pt-1">
          <div className="min-w-0 flex-1">
            <Label htmlFor="ty-show-cta" className="text-xs font-medium">
              Show CTA Button
            </Label>
            <p className="text-[11px] leading-snug text-muted-foreground">
              Display an action button below the confirmation message
            </p>
          </div>
          <Switch
            id="ty-show-cta"
            className="shrink-0"
            checked={Boolean(tyCtaShow)}
            onCheckedChange={(checked) =>
              updateThankYou((prev) => ({
                ...prev,
                cta: { ...(prev.cta ?? {}), show: checked },
              }))
            }
          />
        </div>

        {tyCtaShow && (
          <div className="grid grid-cols-1 gap-2 @[320px]:grid-cols-2">
            <div className="min-w-0 space-y-1">
              <Label htmlFor="ty-cta-label" className="text-xs font-medium">
                CTA Label
              </Label>
              <Input
                id="ty-cta-label"
                value={tyCtaLabel}
                placeholder="Go to portal"
                onChange={(e) =>
                  updateThankYou((prev) => ({
                    ...prev,
                    cta: {
                      ...(prev.cta ?? {}),
                      show: true,
                      label: e.target.value || undefined,
                    },
                  }))
                }
                className="h-8 text-xs"
              />
            </div>
            <div className="min-w-0 space-y-1">
              <Label htmlFor="ty-cta-url" className="text-xs font-medium">
                CTA URL
              </Label>
              <Input
                id="ty-cta-url"
                type="url"
                value={tyCtaUrl}
                placeholder="https://..."
                onChange={(e) =>
                  updateThankYou((prev) => ({
                    ...prev,
                    cta: {
                      ...(prev.cta ?? {}),
                      show: true,
                      url: e.target.value || undefined,
                    },
                  }))
                }
                className="h-8 text-xs"
              />
            </div>
          </div>
        )}

        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0 flex-1">
            <Label
              htmlFor="ty-show-order-summary"
              className="text-xs font-medium"
            >
              Show Order Summary
            </Label>
            <p className="text-[11px] leading-snug text-muted-foreground">
              Include purchased passes and total paid
            </p>
          </div>
          <Switch
            id="ty-show-order-summary"
            className="shrink-0"
            checked={Boolean(effectiveTy.show_order_summary)}
            onCheckedChange={(checked) =>
              updateThankYou((prev) => ({
                ...prev,
                show_order_summary: checked,
              }))
            }
          />
        </div>
      </div>
    </div>
  )
}
