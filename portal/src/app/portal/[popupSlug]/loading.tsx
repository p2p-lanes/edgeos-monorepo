import { Loader } from "@/components/ui/Loader"

/**
 * Shown the moment a popup page is opened, while its route loads. Sidebar
 * and in-page navigation use `router.push`; with this boundary a prefetched
 * route switches at once instead of leaving the previous page on screen
 * until the server answers.
 */
export default function PopupPageLoading() {
  return <Loader />
}
