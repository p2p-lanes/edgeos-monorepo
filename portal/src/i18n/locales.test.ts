import { describe, expect, it } from "vitest"
import en from "./locales/en.json"
import es from "./locales/es.json"
import is from "./locales/is.json"
import zh from "./locales/zh.json"

type Messages = { [key: string]: string | Messages }

const flatten = (messages: Messages, prefix = ""): Record<string, unknown> =>
  Object.fromEntries(
    Object.entries(messages).flatMap(([key, value]) =>
      value !== null && typeof value === "object"
        ? Object.entries(flatten(value, `${prefix}${key}.`))
        : [[`${prefix}${key}`, value]],
    ),
  )

const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/

const english = flatten(en)
// i18next resolves a plural key through its suffixed forms and falls back to
// the bare key, so a locale may use either shape for keys English pluralises.
const englishBases = new Set(
  Object.keys(english).map((key) => key.replace(PLURAL_SUFFIX, "")),
)

// Missing keys fall back to English, so full parity is not enforced yet
// (is and zh lag behind). These namespaces shipped fully translated and must
// stay that way.
const REQUIRED_EVERYWHERE = [
  "status.pending_fee",
  "cta.pending_fee",
  "checkout.recipient_assignment",
]

describe.each(
  Object.entries({ es, is, zh }),
)("%s locale", (_locale, messages) => {
  const translated = flatten(messages as Messages)

  it("only defines keys that exist in English", () => {
    const unknown = Object.keys(translated).filter(
      (key) =>
        !(key in english) && !englishBases.has(key.replace(PLURAL_SUFFIX, "")),
    )
    expect(unknown).toEqual([])
  })

  it("has a non-empty string wherever English does", () => {
    const blank = Object.entries(translated).filter(
      ([key, value]) =>
        typeof value !== "string" || (value.trim() === "" && english[key]),
    )
    expect(blank).toEqual([])
  })

  it.each(REQUIRED_EVERYWHERE)("translates every key under %s", (path) => {
    const required = Object.keys(english).filter(
      (key) => key === path || key.startsWith(`${path}.`),
    )
    expect(required.length).toBeGreaterThan(0)
    expect(required.filter((key) => !translated[key])).toEqual([])
  })
})
