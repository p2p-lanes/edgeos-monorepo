import { afterEach, beforeEach, expect, it } from "vitest"
import { OpenAPI } from "@/client"
import "./api-client"
import { setActiveRequestLanguage } from "./language-storage"

async function runInterceptors(headers: Record<string, string>) {
  let config = { headers } as { headers: Record<string, string> }
  for (const fn of OpenAPI.interceptors.request._fns) {
    config = (await fn(config as never)) as typeof config
  }
  return config.headers
}

beforeEach(() => setActiveRequestLanguage("es"))
afterEach(() => setActiveRequestLanguage(null))

it("labels a request with the language on screen", async () => {
  expect((await runInterceptors({}))["Accept-Language"]).toBe("es")
})

it("keeps the language a request names, so it matches its cache key", async () => {
  const headers = await runInterceptors({ "Accept-Language": "en" })
  expect(headers["Accept-Language"]).toBe("en")
})
