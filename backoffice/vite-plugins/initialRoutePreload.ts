import type { HtmlTagDescriptor, Plugin, Rollup } from "vite"

/**
 * Lets the first page load fetch its route code together with the entry
 * chunk instead of one round trip later.
 *
 * Route components are lazy chunks, so the browser only learns about them
 * after the entry has downloaded and run. index.html is static and cannot
 * know whether the visitor is signed in, so a tiny inline script decides:
 * without a token every page ends on /login, so the login route is
 * preloaded; with one, the authenticated layout is, plus the dashboard when
 * the visit starts at "/". It also preloads the main UI font, which would
 * otherwise only be discovered once the stylesheet has been parsed.
 */
export function initialRoutePreload(options: {
  /** Source modules of the login route, the layout and the dashboard. */
  login: string
  layout: string
  dashboard: string
  /** Prefixes of the font files to preload, e.g. "geist-latin-wght-normal". */
  fonts: string[]
}): Plugin {
  return {
    name: "edgeos:initial-route-preload",
    apply: "build",
    transformIndexHtml: {
      order: "post",
      handler(html, ctx) {
        const bundle = ctx.bundle
        if (!bundle) return
        const chunks = Object.values(bundle).filter(
          (output): output is Rollup.OutputChunk => output.type === "chunk",
        )
        const entry = chunks.find((chunk) => chunk.isEntry)
        if (!entry) throw new Error("initialRoutePreload: no entry chunk")
        // Already requested by index.html itself.
        const initial = staticClosure(bundle, entry.fileName)

        // The router plugin splits each route component into a virtual
        // module; the route file itself (options, search validation) stays
        // in the entry chunk.
        const routeFiles = (moduleId: string) => {
          const component = `${moduleId}?tsr-split=component`
          const chunk = chunks.find((c) =>
            c.moduleIds.some((id) => id.endsWith(component)),
          )
          if (!chunk) {
            throw new Error(`initialRoutePreload: no chunk for ${moduleId}`)
          }
          return Array.from(staticClosure(bundle, chunk.fileName))
            .filter((file) => !initial.has(file))
            .map((file) => `/${file}`)
        }

        const login = routeFiles(options.login)
        const layout = routeFiles(options.layout)
        const dashboard = routeFiles(options.dashboard).filter(
          (file) => !layout.includes(file),
        )

        const script = `(function(){try{var a=localStorage.getItem("access_token")||/[#&]token=/.test(location.hash),p=location.pathname,l=a?${JSON.stringify(layout)}.concat(p==="/"||p==="/login"?${JSON.stringify(dashboard)}:[]):${JSON.stringify(login)};for(var i=0;i<l.length;i++){var e=document.createElement("link");e.rel="modulepreload";e.crossOrigin="";e.href=l[i];document.head.appendChild(e)}}catch(_){}})()`

        const fontTags: HtmlTagDescriptor[] = options.fonts.map((prefix) => {
          const font = Object.values(bundle).find(
            (output) =>
              output.type === "asset" &&
              output.fileName.startsWith(`assets/${prefix}-`) &&
              output.fileName.endsWith(".woff2"),
          )
          if (!font) throw new Error(`initialRoutePreload: no font ${prefix}`)
          return {
            tag: "link",
            attrs: {
              rel: "preload",
              as: "font",
              type: "font/woff2",
              href: `/${font.fileName}`,
              crossorigin: "",
            },
            injectTo: "head",
          }
        })

        // Right before the entry script: early enough to start with it, and
        // ahead of the stylesheet, which would block an inline script.
        const entryTag = html.indexOf('<script type="module"')
        if (entryTag === -1) {
          throw new Error("initialRoutePreload: no entry script in index.html")
        }
        return {
          html: `${html.slice(0, entryTag)}<script>${script}</script>\n    ${html.slice(entryTag)}`,
          tags: fontTags,
        }
      },
    },
  }
}

/** A chunk plus every chunk it imports statically, transitively. */
function staticClosure(bundle: Rollup.OutputBundle, fileName: string) {
  const seen = new Set<string>()
  const visit = (file: string) => {
    if (seen.has(file)) return
    seen.add(file)
    const output = bundle[file]
    if (output?.type === "chunk") output.imports.forEach(visit)
  }
  visit(fileName)
  return seen
}
