import type { Metadata } from "next"
import { isStudioPreviewPage } from "@/lib/theme-preview"
import StudioPreviewClient from "./StudioPreviewClient"

/** An internal tool for the backoffice Theme Studio: keep it out of search. */
export const metadata: Metadata = {
  title: "Theme preview",
  robots: { index: false, follow: false },
}

/**
 * Multi-screen theme preview for the backoffice Theme Studio, embedded in an
 * iframe. It renders sample content only (no attendee data, no API calls
 * beyond the tenant the root layout already resolves), so it needs no
 * session. The theme itself only arrives from an allowed backoffice origin;
 * see `lib/theme-preview`.
 */
export default async function StudioPreviewPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const { page } = await searchParams
  const requested = Array.isArray(page) ? page[0] : page
  const initialPage = isStudioPreviewPage(requested) ? requested : "home"

  return <StudioPreviewClient initialPage={initialPage} />
}
