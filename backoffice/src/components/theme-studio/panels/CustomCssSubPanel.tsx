import {
  EDGEOS_CSS_HOOKS,
  getUtf8ByteLength,
  MAX_CUSTOM_CSS_BYTES,
  sanitizeCustomCss,
} from "@edgeos/shared-theme"
import Editor from "@monaco-editor/react"
import {
  AlertTriangle,
  ChevronDown,
  Copy,
  Download,
  Plus,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react"
import { type ChangeEvent, useMemo, useRef, useState } from "react"
import { toast } from "sonner"
import { useTheme } from "@/components/theme-provider"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"
import { hasSectionOverride, resetSectionInLayer } from "../themeHelpers"
import type { StudioInspectorContext } from "../types"
import type { ThemeHistorySetOptions } from "../useThemeHistory"
import { SectionHeader } from "./SectionHeader"

interface CssSnippet {
  id: string
  label: string
  hint: string
  code: string
}

export const CUSTOM_CSS_SNIPPETS: readonly CssSnippet[] = [
  {
    id: "neon-glow-cards",
    label: "Neon Glow Cards",
    hint: "Soft primary halo & hover lift on cards",
    code: `/* Neon Glow Cards */
[data-edgeos-part="card"] {
  box-shadow: 0 0 24px color-mix(in oklab, var(--primary) 26%, transparent);
  transition: transform 180ms ease, box-shadow 180ms ease;
}

[data-edgeos-part="card"]:hover {
  transform: translateY(-2px);
  box-shadow: 0 6px 32px color-mix(in oklab, var(--primary) 40%, transparent);
}`,
  },
  {
    id: "animated-gradient-cta",
    label: "Animated Gradient CTA",
    hint: "Shifting brand gradient on primary buttons",
    code: `/* Animated Gradient CTA */
@keyframes edgeos-cta-shift {
  0% { background-position: 0% 50%; }
  50% { background-position: 100% 50%; }
  100% { background-position: 0% 50%; }
}

[data-edgeos-part="button-primary"] {
  background-image: linear-gradient(120deg, var(--primary), var(--accent, var(--primary)), var(--primary));
  background-size: 200% 200%;
  animation: edgeos-cta-shift 5s ease infinite;
}`,
  },
  {
    id: "editorial-hairline-sidebar",
    label: "Editorial Hairline Sidebar",
    hint: "Crisp hairline border & subtle backdrop blur",
    code: `/* Editorial Hairline Sidebar */
[data-edgeos-part="sidebar"] {
  border-right: 1px solid color-mix(in oklab, var(--foreground) 14%, transparent);
  backdrop-filter: blur(12px);
}`,
  },
] as const

export function CustomCssSubPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const { resolvedTheme } = useTheme()
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [hooksOpen, setHooksOpen] = useState(false)

  const css = effective.custom_css ?? ""
  const enabled = effective.custom_css_enabled !== false
  const byteCount = getUtf8ByteLength(css)
  const overLimit = byteCount > MAX_CUSTOM_CSS_BYTES

  const { warnings } = useMemo(() => sanitizeCustomCss(css), [css])

  const updateCss = (nextCss: string, options?: ThemeHistorySetOptions) => {
    onChange((prev) => {
      const next = { ...prev }
      if (nextCss.trim() === "") {
        delete next.custom_css
      } else {
        next.custom_css = nextCss
      }
      return next
    }, options)
  }

  const appendCssBlock = (block: string) => {
    const trimmed = css.trimEnd()
    const combined = trimmed ? `${trimmed}\n\n${block}` : block
    if (getUtf8ByteLength(combined) > MAX_CUSTOM_CSS_BYTES) {
      toast.error(
        `Custom CSS cannot exceed ${MAX_CUSTOM_CSS_BYTES.toLocaleString()} UTF-8 bytes.`,
      )
      return
    }
    updateCss(combined)
  }

  const handleUploadFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ""
    if (!file) return

    if (file.size > MAX_CUSTOM_CSS_BYTES) {
      toast.error(
        `File exceeds the ${Math.round(MAX_CUSTOM_CSS_BYTES / 1000)}KB custom CSS limit.`,
      )
      return
    }

    try {
      const text = await file.text()
      if (getUtf8ByteLength(text) > MAX_CUSTOM_CSS_BYTES) {
        toast.error(
          `CSS exceeds the ${MAX_CUSTOM_CSS_BYTES.toLocaleString()} UTF-8 byte limit.`,
        )
        return
      }
      updateCss(text)
      toast.success(`Loaded ${file.name}`)
    } catch {
      toast.error("Could not read the selected CSS file.")
    }
  }

  const handleDownload = () => {
    if (!css.trim()) return
    const blob = new Blob([css], { type: "text/css;charset=utf-8" })
    const url = URL.createObjectURL(blob)
    const link = document.createElement("a")
    link.href = url
    link.download = "edgeos-theme.css"
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
  }

  const handleCopySelector = async (selector: string) => {
    try {
      await navigator.clipboard.writeText(selector)
      toast.success(`Copied ${selector}`)
    } catch {
      toast.error("Could not copy selector to clipboard.")
    }
  }

  const handleClear = () => {
    onChange((prev) => {
      const next = { ...prev }
      delete next.custom_css
      return next
    })
  }

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Advanced Custom CSS"
        description="Layer safe, scoped CSS overrides on top of theme tokens."
        hasOverride={hasSectionOverride(draft, "custom_css")}
        onReset={() =>
          onChange((prev) => resetSectionInLayer(prev, "custom_css"))
        }
      />

      {/* Kill-switch */}
      <div className="flex items-center justify-between gap-2 rounded-lg border bg-muted/30 px-3 py-2">
        <div className="min-w-0 flex-1 space-y-0.5">
          <Label
            htmlFor="custom-css-enabled-switch"
            className="text-xs font-medium"
          >
            Enable Custom CSS
          </Label>
          <p className="text-[11px] leading-snug text-muted-foreground">
            Instant kill-switch without losing your rules.
          </p>
        </div>
        <Switch
          id="custom-css-enabled-switch"
          className="shrink-0"
          checked={enabled}
          onCheckedChange={(checked) =>
            onChange((prev) => ({ ...prev, custom_css_enabled: checked }))
          }
        />
      </div>

      {/* File actions + Counter */}
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex flex-wrap items-center gap-1">
          <input
            ref={fileInputRef}
            type="file"
            accept=".css,text/css"
            className="hidden"
            onChange={handleUploadFile}
            data-testid="custom-css-file-input"
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 gap-1 px-2 text-[11px]"
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload className="h-3 w-3" />
            Upload .css
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-7 gap-1 px-2 text-[11px]"
            onClick={handleDownload}
            disabled={!css.trim()}
          >
            <Download className="h-3 w-3" />
            Download .css
          </Button>
        </div>

        <div className="flex items-center gap-1.5">
          <span
            className={cn(
              "whitespace-nowrap font-mono text-[10px]",
              overLimit
                ? "font-semibold text-destructive"
                : "text-muted-foreground",
            )}
            data-testid="custom-css-char-counter"
          >
            {byteCount.toLocaleString()} /{" "}
            {MAX_CUSTOM_CSS_BYTES.toLocaleString()} bytes
          </span>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-6 shrink-0 gap-1 whitespace-nowrap px-1.5 text-[11px] text-muted-foreground hover:text-destructive"
            onClick={handleClear}
            disabled={!css}
          >
            <Trash2 className="h-3 w-3" />
            Clear
          </Button>
        </div>
      </div>

      {/* Code Editor */}
      <div
        className={cn(
          "overflow-hidden rounded-lg border bg-background",
          !enabled && "opacity-60",
        )}
      >
        <Editor
          height="280px"
          language="css"
          theme={resolvedTheme === "dark" ? "vs-dark" : "light"}
          value={css}
          onChange={(val) => updateCss(val ?? "", { mergeKey: "custom_css" })}
          options={{
            minimap: { enabled: false },
            wordWrap: "on",
            fontSize: 12,
            lineNumbers: "on",
            scrollBeyondLastLine: false,
            tabSize: 2,
          }}
          loading={
            <textarea
              aria-label="Custom CSS editor"
              value={css}
              onChange={(e) =>
                updateCss(e.target.value, { mergeKey: "custom_css" })
              }
              placeholder="/* Write CSS targeting [data-edgeos-part=&quot;card&quot;]... */"
              className="h-[280px] w-full resize-none bg-background p-3 font-mono text-xs text-foreground outline-none"
            />
          }
        />
      </div>

      {/* Live Sanitizer Warnings */}
      {warnings.length > 0 && (
        <div
          role="alert"
          data-testid="custom-css-sanitizer-warnings"
          className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-2.5 text-amber-900 dark:text-amber-200"
        >
          <div className="flex items-center gap-1.5 text-[11px] font-semibold">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
            <span>Sanitizer will strip disallowed rules on preview & save</span>
          </div>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px]">
            {warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      )}

      <Separator />

      {/* Quick Starter Snippets */}
      <div className="space-y-2">
        <div className="flex items-center gap-1.5">
          <Sparkles className="h-3.5 w-3.5 text-primary" />
          <Label className="text-xs font-medium">Quick Snippets</Label>
        </div>
        <div className="grid grid-cols-1 gap-1.5">
          {CUSTOM_CSS_SNIPPETS.map((snippet) => (
            <button
              key={snippet.id}
              type="button"
              onClick={() => appendCssBlock(snippet.code)}
              className="flex w-full min-w-0 items-center justify-between gap-2 overflow-hidden rounded-md border border-border bg-muted/20 px-2.5 py-2 text-left transition-colors hover:border-primary/50 hover:bg-muted/50"
            >
              <div className="min-w-0">
                <div className="truncate text-[11px] font-medium text-foreground">
                  {snippet.label}
                </div>
                <div className="text-[10px] text-muted-foreground">
                  {snippet.hint}
                </div>
              </div>
              <Plus className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            </button>
          ))}
        </div>
      </div>

      <Separator />

      {/* Collapsible Stable Hooks Cheat Sheet */}
      <Collapsible open={hooksOpen} onOpenChange={setHooksOpen}>
        <CollapsibleTrigger asChild>
          <button
            type="button"
            className="flex w-full min-w-0 items-center justify-between gap-2 rounded-md px-1 py-1 text-left text-xs font-medium text-foreground hover:text-primary"
          >
            <span className="truncate">
              Stable CSS Hooks ({EDGEOS_CSS_HOOKS.length})
            </span>
            <ChevronDown
              className={cn(
                "h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform",
                hooksOpen && "rotate-180",
              )}
            />
          </button>
        </CollapsibleTrigger>
        <CollapsibleContent className="mt-2 space-y-1.5">
          <p className="text-[11px] text-muted-foreground">
            Prefer these stable attributes over utility classes so updates stay
            resilient.
          </p>
          <div className="space-y-1">
            {EDGEOS_CSS_HOOKS.map((hook) => (
              <div
                key={hook.selector}
                className="flex items-center justify-between gap-2 rounded-md border bg-muted/20 px-2 py-1.5"
              >
                <div className="min-w-0">
                  <div className="wrap-anywhere font-mono text-[10px] font-medium text-foreground">
                    {hook.selector}
                  </div>
                  <div className="text-[10px] text-muted-foreground">
                    {hook.label} — {hook.description}
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-0.5">
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6"
                    title={`Copy ${hook.selector}`}
                    aria-label={`Copy ${hook.selector}`}
                    onClick={() => handleCopySelector(hook.selector)}
                  >
                    <Copy className="h-3 w-3" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6"
                    title={`Insert ${hook.selector}`}
                    aria-label={`Insert ${hook.selector}`}
                    onClick={() => appendCssBlock(`${hook.selector} {\n  \n}`)}
                  >
                    <Plus className="h-3 w-3" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}
