import { Loader } from "@/components/ui/Loader"

/**
 * Immediate feedback while a gathering page's route loads: the sidebar
 * navigates with `router.push`, which otherwise leaves the previous page on
 * screen until the server answers. Same spinner the pages show while their
 * data loads, so it hands over to them without a jump. It fades in after a
 * short delay, so a navigation that resolves at once shows no spinner flash.
 */
export default function PopupPageLoading() {
  return (
    <div className="h-full w-full animate-[auth-fade-in_200ms_ease-out_150ms_both]">
      <Loader />
    </div>
  )
}
