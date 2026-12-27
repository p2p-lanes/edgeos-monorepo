"use client"

import "@/i18n/config"
import type { ReactNode } from "react"
import { LanguageProvider } from "@/providers/languageProvider"
import ThemeProvider from "@/providers/themeProvider"

/** Login dresses in the tenant's theme (and the studio's live preview); the
 *  palette itself is already on <html> from the server render. */
const AuthLayout = ({ children }: { children: ReactNode }) => {
  return (
    <LanguageProvider>
      <ThemeProvider>{children}</ThemeProvider>
    </LanguageProvider>
  )
}

export default AuthLayout
