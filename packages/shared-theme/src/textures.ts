import type {
  BackgroundScale,
  GradientPresetId,
  SurfaceBackground,
  TextureId,
} from "./schema"

export interface TextureDefinition {
  id: TextureId
  label: string
  description: string
  defaultOpacity: number
  defaultScale: BackgroundScale
}

export const TEXTURE_DEFINITIONS: readonly TextureDefinition[] = [
  {
    id: "grain",
    label: "Film Grain",
    description: "Subtle analog paper & film noise",
    defaultOpacity: 12,
    defaultScale: "md",
  },
  {
    id: "dots",
    label: "Dot Grid",
    description: "Clean architectural dot matrix",
    defaultOpacity: 18,
    defaultScale: "md",
  },
  {
    id: "grid",
    label: "Blueprint Grid",
    description: "Fine drafting graph lines",
    defaultOpacity: 12,
    defaultScale: "md",
  },
  {
    id: "topographic",
    label: "Topographic",
    description: "Organic elevation contour lines",
    defaultOpacity: 14,
    defaultScale: "lg",
  },
  {
    id: "paper",
    label: "Linen Paper",
    description: "Soft woven editorial fiber",
    defaultOpacity: 16,
    defaultScale: "md",
  },
  {
    id: "hatch",
    label: "Diagonal Hatch",
    description: "Crisp 45-degree micro-stripes",
    defaultOpacity: 12,
    defaultScale: "md",
  },
  {
    id: "geometric",
    label: "Geometric",
    description: "Isometric diamond tiling",
    defaultOpacity: 12,
    defaultScale: "md",
  },
  {
    id: "halftone",
    label: "Halftone",
    description: "Print-inspired staggered dots",
    defaultOpacity: 14,
    defaultScale: "md",
  },
] as const

export interface GradientPresetDefinition {
  id: GradientPresetId
  label: string
  description: string
}

export const GRADIENT_PRESETS: readonly GradientPresetDefinition[] = [
  {
    id: "aurora",
    label: "Aurora Mesh",
    description: "Soft multi-point ambient glow",
  },
  {
    id: "mesh_soft",
    label: "Soft Wash",
    description: "Gentle corner wash from primary & accent",
  },
  {
    id: "radial_glow",
    label: "Top Spotlight",
    description: "Focused radial bloom behind the header",
  },
  {
    id: "diagonal",
    label: "Diagonal Sweep",
    description: "Smooth angled brand gradient",
  },
  {
    id: "sunset",
    label: "Warm Horizon",
    description: "Dual-tone horizon blend",
  },
  {
    id: "spotlight",
    label: "Center Aura",
    description: "Subtle central halo",
  },
] as const

const SCALE_MULT: Record<BackgroundScale, number> = {
  sm: 0.7,
  md: 1,
  lg: 1.5,
}

function encodeSvgDataUri(svg: string): string {
  return `url("data:image/svg+xml,${encodeURIComponent(svg.replace(/\s+/g, " ").trim())}")`
}

/**
 * Generates a crisp, tintable inline SVG data-URI pattern for the given
 * texture ID. Because every parameter is typed/sanitized, this cannot inject
 * arbitrary CSS or script content.
 */
export function buildTextureBackground(
  texture: TextureId,
  options?: {
    tint?: string
    scale?: BackgroundScale
  },
): { backgroundImage: string; backgroundSize: string; backgroundRepeat: string } {
  const rawTint = options?.tint?.trim()
  const safeTint =
    rawTint && /^#[0-9a-fA-F]{3,8}$/.test(rawTint) ? rawTint : "#64748b"
  const mult = SCALE_MULT[options?.scale ?? "md"]

  switch (texture) {
    case "grain": {
      const size = Math.round(180 * mult)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><filter id="n"><feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="3" stitchTiles="stitch"/></filter><rect width="100%" height="100%" filter="url(#n)" opacity="0.9"/></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
    case "dots": {
      const size = Math.round(20 * mult)
      const r = (1.15 * mult).toFixed(2)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="${safeTint}"/></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
    case "grid": {
      const size = Math.round(32 * mult)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><path d="M ${size} 0 L 0 0 0 ${size}" fill="none" stroke="${safeTint}" stroke-width="1"/></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
    case "topographic": {
      const size = Math.round(160 * mult)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 160 160"><g fill="none" stroke="${safeTint}" stroke-width="1"><path d="M0 32 C40 12, 80 52, 120 28 C140 16, 150 24, 160 32"/><path d="M0 72 C36 50, 76 92, 118 68 C140 55, 152 64, 160 72"/><path d="M0 116 C44 96, 84 136, 126 112 C142 102, 152 108, 160 116"/><path d="M0 152 C42 134, 86 164, 128 144 C144 138, 152 146, 160 152"/></g></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
    case "paper": {
      const size = Math.round(140 * mult)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><filter id="p"><feTurbulence type="fractalNoise" baseFrequency="0.65 0.18" numOctaves="2" stitchTiles="stitch"/><feColorMatrix type="saturate" values="0"/></filter><rect width="100%" height="100%" filter="url(#p)" opacity="0.55"/></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
    case "hatch": {
      const size = Math.round(16 * mult)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 16 16"><path d="M-2,2 l4,-4 M0,16 l16,-16 M14,18 l4,-4" stroke="${safeTint}" stroke-width="1"/></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
    case "geometric": {
      const size = Math.round(40 * mult)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 40 40"><path d="M20 0 L40 20 L20 40 L0 20 Z" fill="none" stroke="${safeTint}" stroke-width="0.9"/></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
    case "halftone": {
      const size = Math.round(24 * mult)
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 24 24"><circle cx="6" cy="6" r="1.4" fill="${safeTint}"/><circle cx="18" cy="18" r="1.4" fill="${safeTint}"/><circle cx="18" cy="6" r="0.8" fill="${safeTint}"/><circle cx="6" cy="18" r="0.8" fill="${safeTint}"/></svg>`
      return {
        backgroundImage: encodeSvgDataUri(svg),
        backgroundSize: `${size}px ${size}px`,
        backgroundRepeat: "repeat",
      }
    }
  }
}

/**
 * Generates an ambient CSS gradient using CSS custom properties (`--primary`,
 * `--accent`, `--secondary`) so it automatically harmonizes with the active
 * brand palette.
 */
export function buildAmbientGradient(
  preset: GradientPresetId,
  intensityPct = 28,
): string {
  const clamped = Math.max(4, Math.min(85, Math.round(intensityPct)))
  const soft = Math.max(3, Math.round(clamped * 0.65))

  switch (preset) {
    case "aurora":
      return [
        `radial-gradient(ellipse 70% 50% at 15% 10%, color-mix(in oklab, var(--primary) ${clamped}%, transparent), transparent 70%)`,
        `radial-gradient(ellipse 60% 45% at 85% 20%, color-mix(in oklab, var(--accent) ${soft}%, transparent), transparent 70%)`,
        `radial-gradient(ellipse 55% 45% at 50% 95%, color-mix(in oklab, var(--secondary) ${soft}%, transparent), transparent 75%)`,
      ].join(", ")
    case "mesh_soft":
      return [
        `radial-gradient(circle at 0% 0%, color-mix(in oklab, var(--primary) ${clamped}%, transparent), transparent 55%)`,
        `radial-gradient(circle at 100% 100%, color-mix(in oklab, var(--accent) ${soft}%, transparent), transparent 55%)`,
      ].join(", ")
    case "radial_glow":
      return `radial-gradient(ellipse 80% 45% at 50% -10%, color-mix(in oklab, var(--primary) ${clamped}%, transparent), transparent 70%)`
    case "diagonal":
      return `linear-gradient(135deg, color-mix(in oklab, var(--primary) ${clamped}%, transparent) 0%, transparent 48%, color-mix(in oklab, var(--accent) ${soft}%, transparent) 100%)`
    case "sunset":
      return [
        `linear-gradient(180deg, color-mix(in oklab, var(--primary) ${clamped}%, transparent) 0%, transparent 55%)`,
        `radial-gradient(ellipse 90% 40% at 50% 100%, color-mix(in oklab, var(--accent) ${clamped}%, transparent), transparent 70%)`,
      ].join(", ")
    case "spotlight":
      return `radial-gradient(circle at 50% 40%, color-mix(in oklab, var(--primary) ${clamped}%, transparent), transparent 65%)`
  }
}

export function hasVisibleSurfaceBackground(
  bg: SurfaceBackground | undefined | null,
): boolean {
  if (!bg || !bg.type || bg.type === "none") return false
  if (bg.type === "media") return Boolean(bg.media_url)
  return true
}
