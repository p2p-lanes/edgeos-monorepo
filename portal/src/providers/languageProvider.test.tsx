import { act, fireEvent, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { beforeEach, describe, expect, it, vi } from "vitest"
import i18n, { isLanguageLoaded } from "@/i18n/config"
import { LANGUAGE_STORAGE_KEY } from "@/lib/language-storage"
import { renderWithQueryClient } from "@/test/query"
import { CityContext } from "./cityProvider"
import { LanguageProvider, useLanguage } from "./languageProvider"

vi.mock("next/navigation", async () => {
  const { createRouterMock } = await import("@/test/navigation")
  return {
    useRouter: () => createRouterMock(),
    usePathname: () => "/portal/festival",
    useSearchParams: () => new URLSearchParams(),
  }
})

vi.mock("@/components/ui/Loader", () => ({
  Loader: () => <div data-testid="language-loader" />,
}))

const popup = {
  id: "popup-1",
  slug: "festival",
  supported_languages: ["en", "es", "zh"],
  default_language: "en",
}

function Probe() {
  const { t } = useTranslation()
  const { setLanguage } = useLanguage()
  return (
    <div>
      <p data-testid="label">{t("common.continue")}</p>
      <button type="button" onClick={() => setLanguage("zh")}>
        switch
      </button>
    </div>
  )
}

function renderProvider(children: ReactNode = <Probe />) {
  return renderWithQueryClient(
    <CityContext.Provider
      value={{
        getCity: () => popup as never,
        getPopups: () => [],
        setCityPreselected: () => {},
        popupsLoaded: true,
      }}
    >
      <LanguageProvider>{children}</LanguageProvider>
    </CityContext.Provider>,
  )
}

describe("LanguageProvider", () => {
  beforeEach(async () => {
    localStorage.clear()
    await act(() => i18n.changeLanguage("en"))
  })

  it("renders English right away without fetching a locale", () => {
    renderProvider()

    expect(screen.getByTestId("label").textContent).toBe("Continue")
    expect(isLanguageLoaded("es")).toBe(false)
  })

  it("waits for a stored locale instead of flashing English", async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "es")

    renderProvider()

    // The locale is fetched on demand: nothing translated renders meanwhile.
    expect(screen.getByTestId("language-loader")).toBeTruthy()
    expect(screen.queryByTestId("label")).toBeNull()

    expect((await screen.findByTestId("label")).textContent).toBe("Continuar")
    expect(i18n.language).toBe("es")
  })

  it("keeps the current language until a newly chosen locale has loaded", async () => {
    renderProvider()
    expect(isLanguageLoaded("zh")).toBe(false)

    fireEvent.click(screen.getByRole("button", { name: "switch" }))

    // Still English (never raw keys) while zh downloads.
    expect(screen.getByTestId("label").textContent).toBe("Continue")
    await waitFor(() =>
      expect(screen.getByTestId("label").textContent).toBe("继续"),
    )
    expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("zh")
  })
})
