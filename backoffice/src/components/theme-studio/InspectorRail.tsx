import {
  Award,
  Box,
  Code2,
  Image as ImageIcon,
  Layout,
  Palette,
  SlidersHorizontal,
  Sparkles,
  Type,
  Wand2,
} from "lucide-react"
import { useState } from "react"
import { cn } from "@/lib/utils"
import { BackgroundsSubPanel } from "./panels/BackgroundsSubPanel"
import { BrandThankYouSubPanel } from "./panels/BrandThankYouSubPanel"
import { ColorsSubPanel } from "./panels/ColorsSubPanel"
import { CustomCssSubPanel } from "./panels/CustomCssSubPanel"
import { LayoutSubPanel } from "./panels/LayoutSubPanel"
import { PresetsPanel } from "./panels/PresetsPanel"
import { QuickSetupPanel } from "./panels/QuickSetupPanel"
import { ShapeSubPanel } from "./panels/ShapeSubPanel"
import { TypographySubPanel } from "./panels/TypographySubPanel"
import type {
  CustomizeSubTab,
  InspectorTopTab,
  StudioInspectorContext,
} from "./types"

const TOP_TABS: {
  id: InspectorTopTab
  label: string
  icon: typeof Sparkles
}[] = [
  { id: "presets", label: "Presets", icon: Sparkles },
  { id: "quick", label: "Quick Setup", icon: Wand2 },
  { id: "customize", label: "Customize", icon: SlidersHorizontal },
]

const CUSTOMIZE_SUB_TABS: {
  id: CustomizeSubTab
  label: string
  icon: typeof Palette
}[] = [
  { id: "colors", label: "Colors", icon: Palette },
  { id: "typography", label: "Typography", icon: Type },
  { id: "backgrounds", label: "Backgrounds", icon: ImageIcon },
  { id: "layout", label: "Layout", icon: Layout },
  { id: "shape", label: "Shape", icon: Box },
  { id: "brand", label: "Brand & Thank-You", icon: Award },
  { id: "css", label: "CSS", icon: Code2 },
]

export function InspectorRail(ctx: StudioInspectorContext) {
  const [topTab, setTopTab] = useState<InspectorTopTab>("presets")
  const [subTab, setSubTab] = useState<CustomizeSubTab>("colors")

  return (
    <div className="@container/rail flex h-full min-h-0 min-w-0 flex-col overflow-hidden bg-background">
      {/* Progressive-disclosure 3-tab header */}
      <div className="shrink-0 border-b px-3 pt-2.5">
        <div
          className="grid grid-cols-3 gap-1 rounded-lg bg-muted/50 p-1"
          role="tablist"
          aria-label="Theme Studio inspector sections"
        >
          {TOP_TABS.map((tab) => {
            const Icon = tab.icon
            const active = topTab === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setTopTab(tab.id)}
                className={cn(
                  "inline-flex min-h-8 min-w-0 items-center justify-center gap-1.5 rounded-md px-1 text-xs font-medium transition-all",
                  active
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Icon className="hidden h-3.5 w-3.5 shrink-0 @min-[360px]/rail:block" />
                <span>{tab.label}</span>
              </button>
            )
          })}
        </div>

        {/* Customize 7 sub-tabs */}
        {topTab === "customize" && (
          <div
            className="mt-2 flex flex-wrap gap-1 pb-2"
            role="tablist"
            aria-label="Customize categories"
          >
            {CUSTOMIZE_SUB_TABS.map((tab) => {
              const Icon = tab.icon
              const active = subTab === tab.id
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setSubTab(tab.id)}
                  className={cn(
                    "inline-flex h-7 items-center gap-1 whitespace-nowrap rounded-md border px-2 text-[11px] font-medium transition-colors",
                    active
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-transparent bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground",
                  )}
                >
                  <Icon className="hidden h-3 w-3 shrink-0 @min-[360px]/rail:block" />
                  <span>{tab.label}</span>
                </button>
              )
            })}
          </div>
        )}
        {topTab !== "customize" && <div className="h-2.5" />}
      </div>

      {/* Scrollable inspector content */}
      <div className="@container min-h-0 flex-1 overflow-y-auto wrap-anywhere px-4 py-4">
        {topTab === "presets" && <PresetsPanel {...ctx} />}
        {topTab === "quick" && <QuickSetupPanel {...ctx} />}
        {topTab === "customize" && (
          <>
            {subTab === "colors" && <ColorsSubPanel {...ctx} />}
            {subTab === "typography" && <TypographySubPanel {...ctx} />}
            {subTab === "backgrounds" && <BackgroundsSubPanel {...ctx} />}
            {subTab === "layout" && <LayoutSubPanel {...ctx} />}
            {subTab === "shape" && <ShapeSubPanel {...ctx} />}
            {subTab === "brand" && <BrandThankYouSubPanel {...ctx} />}
            {subTab === "css" && <CustomCssSubPanel {...ctx} />}
          </>
        )}
      </div>
    </div>
  )
}
