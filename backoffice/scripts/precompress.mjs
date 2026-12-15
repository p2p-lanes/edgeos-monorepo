#!/usr/bin/env node
/**
 * Writes a gzip -9 copy (`file.gz`) next to every compressible file of the
 * build, for nginx's `gzip_static`. Compressing once at build time lets the
 * server send the smallest gzip without spending CPU per request; on the fly
 * nginx uses level 1, which made the entry chunk about 15% larger.
 *
 *   node backoffice/scripts/precompress.mjs backoffice/dist
 *
 * Fonts and images are already compressed and are skipped, as are files so
 * small that compression would not pay off (nginx's gzip_min_length).
 */
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs"
import { extname, join } from "node:path"
import { constants, gzipSync } from "node:zlib"

const COMPRESSIBLE = new Set([
  ".css",
  ".html",
  ".js",
  ".json",
  ".mjs",
  ".svg",
  ".txt",
  ".xml",
])
const MIN_SIZE = 256

const root = process.argv[2]
if (!root) {
  console.error("usage: precompress.mjs <dist directory>")
  process.exit(1)
}

let files = 0
let before = 0
let after = 0

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    const stats = statSync(path)
    if (stats.isDirectory()) {
      walk(path)
      continue
    }
    if (!COMPRESSIBLE.has(extname(name)) || stats.size < MIN_SIZE) continue
    const source = readFileSync(path)
    const gzipped = gzipSync(source, { level: constants.Z_BEST_COMPRESSION })
    // nginx would send the .gz even when it is larger; skip those.
    if (gzipped.length >= source.length) continue
    writeFileSync(`${path}.gz`, gzipped)
    files += 1
    before += source.length
    after += gzipped.length
  }
}

walk(root)
console.log(
  `precompress: ${files} files, ${(before / 1024).toFixed(0)} KB -> ${(after / 1024).toFixed(0)} KB gzip`,
)
