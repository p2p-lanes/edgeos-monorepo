import i18n from "i18next"
import { initReactI18next } from "react-i18next"
import { LANGUAGE_STORAGE_KEY } from "@/lib/language-storage"

// Only the default (and fallback) locale ships in the bundle. Every route
// imports this module, so bundling all four locales cost every visitor the
// translations of the three languages they were not reading.
import en from "./locales/en.json"

export const SUPPORTED_LANGUAGES = {
  en: "English",
  es: "Español",
  zh: "中文",
  is: "Íslenska",
} as const

export type SupportedLanguage = keyof typeof SUPPORTED_LANGUAGES

export const DEFAULT_LANGUAGE: SupportedLanguage = "en"

type Messages = { [key: string]: string | Messages }

// One chunk per locale, fetched the first time a visitor needs it.
const LOCALE_LOADERS: Record<
  Exclude<SupportedLanguage, typeof DEFAULT_LANGUAGE>,
  () => Promise<{ default: Messages }>
> = {
  es: () => import("./locales/es.json"),
  zh: () => import("./locales/zh.json"),
  is: () => import("./locales/is.json"),
}

const inFlight = new Map<string, Promise<void>>()

function hasLoader(language: string): language is keyof typeof LOCALE_LOADERS {
  return Object.hasOwn(LOCALE_LOADERS, language)
}

/**
 * True when `language` can be shown without a fetch: the bundled default, a
 * locale already loaded, or a language the portal has no translations for
 * (it renders the fallback, as before).
 */
export function isLanguageLoaded(language: string): boolean {
  if (!hasLoader(language)) return true
  return i18n.hasResourceBundle(language, "translation")
}

/**
 * Fetch and register a locale. Resolves once its strings are available;
 * concurrent calls share one request, and a failed fetch can be retried.
 */
export function loadLanguage(language: string): Promise<void> {
  if (isLanguageLoaded(language) || !hasLoader(language)) {
    return Promise.resolve()
  }
  const pending = inFlight.get(language)
  if (pending) return pending

  const request = LOCALE_LOADERS[language]()
    .then((module) => {
      i18n.addResourceBundle(language, "translation", module.default)
    })
    .finally(() => {
      inFlight.delete(language)
    })
  inFlight.set(language, request)
  return request
}

/**
 * The language this visitor most likely reads, from what is known before any
 * popup loads: an explicit ?lang/?locale, the stored choice, then the browser.
 * The language provider makes the final decision (the popup's languages and
 * default can override it); this only picks what to start downloading early.
 */
export function guessInitialLanguage(): string | null {
  if (typeof window === "undefined") return null
  const params = new URLSearchParams(window.location.search)
  let stored: string | null = null
  try {
    stored = localStorage.getItem(LANGUAGE_STORAGE_KEY)
  } catch {
    stored = null
  }
  const candidates = [
    params.get("lang"),
    params.get("locale"),
    stored,
    ...(navigator.languages?.length
      ? navigator.languages
      : [navigator.language]),
  ]
  for (const raw of candidates) {
    const base = raw?.trim().toLowerCase().split("-")[0]
    if (base && Object.hasOwn(SUPPORTED_LANGUAGES, base)) return base
  }
  return null
}

i18n.use(initReactI18next).init({
  resources: {
    en: { translation: en },
  },
  // Other locales are added at runtime with addResourceBundle.
  partialBundledLanguages: true,
  lng: DEFAULT_LANGUAGE,
  fallbackLng: DEFAULT_LANGUAGE,
  interpolation: {
    escapeValue: false,
  },
})

// Start downloading the likely locale while the page boots, so it is usually
// in memory by the time the language provider asks for it.
const initialGuess = guessInitialLanguage()
if (initialGuess && !isLanguageLoaded(initialGuess)) {
  loadLanguage(initialGuess).catch(() => {
    // The provider retries when it needs the locale; English stays usable.
  })
}

export default i18n
