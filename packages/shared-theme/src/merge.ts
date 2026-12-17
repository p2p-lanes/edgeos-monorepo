import { getThemePreset } from "./presets"
import type { ThemeConfig } from "./schema"

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function deepMergeObjects(
  base: Record<string, unknown>,
  override: Record<string, unknown>,
): Record<string, unknown> {
  const result: Record<string, unknown> = { ...base }
  for (const [key, value] of Object.entries(override)) {
    if (value === undefined) continue
    if (value === null) {
      delete result[key]
      continue
    }
    const existing = result[key]
    if (isPlainObject(existing) && isPlainObject(value)) {
      result[key] = deepMergeObjects(existing, value)
    } else if (Array.isArray(value)) {
      result[key] = [...value]
    } else {
      result[key] = value
    }
  }
  return result
}

/**
 * Expands a single ThemeConfig layer: if it specifies a `preset`, the preset's
 * tokens act as the base for that layer and explicit fields in the layer
 * override them.
 */
export function expandThemeLayer(
  layer: ThemeConfig | null | undefined,
): ThemeConfig {
  if (!layer || !isPlainObject(layer)) return {}
  const presetDef = getThemePreset(layer.preset)
  if (!presetDef) return { ...layer }
  return deepMergeObjects(
    presetDef.config as Record<string, unknown>,
    layer as Record<string, unknown>,
  ) as ThemeConfig
}

/**
 * Merges ordered theme layers from lowest to highest precedence:
 *   Tenant defaults -> Popup (Gathering) overrides -> Sales Flow overrides.
 *
 * Rules:
 * - `undefined` fields inherit from lower layers.
 * - Explicit `null` removes an inherited field (acts as reset/suppression).
 * - Nested objects (`colors`, `typography`, `shape`, `backgrounds.*`, `layout`,
 *   `branding`, `thank_you`) merge recursively.
 * - Arrays (`checkout_background_contexts`) replace atomically.
 * - A `preset` declared on a layer is merged into the accumulator FIRST, and
 *   then that layer's own explicit overrides (including `null` suppressions)
 *   are applied on top — matching Python's `merge_theme_configs` 1:1.
 */
export function mergeThemeConfigs(
  ...layers: readonly (ThemeConfig | null | undefined)[]
): ThemeConfig {
  return mergeOntoResolvedTheme(undefined, ...layers)
}

/**
 * Applies layers on top of a theme `mergeThemeConfigs` already produced: the
 * backend's `inherited` parent theme, a checkout runtime theme or a Studio
 * live preview. Its `preset` key is kept (the Studio shows it) but not
 * expanded again, which would bring back tokens a layer cleared with `null`.
 * The layers themselves follow the `mergeThemeConfigs` rules.
 */
export function mergeOntoResolvedTheme(
  resolved: ThemeConfig | null | undefined,
  ...layers: readonly (ThemeConfig | null | undefined)[]
): ThemeConfig {
  let acc: Record<string, unknown> = isPlainObject(resolved)
    ? deepMergeObjects({}, resolved as Record<string, unknown>)
    : {}
  for (const layer of layers) {
    if (!layer || !isPlainObject(layer)) continue
    const presetDef = getThemePreset(layer.preset)
    if (presetDef) {
      acc = deepMergeObjects(
        acc,
        presetDef.config as Record<string, unknown>,
      )
    }
    acc = deepMergeObjects(acc, layer as Record<string, unknown>)
  }
  return acc as ThemeConfig
}
