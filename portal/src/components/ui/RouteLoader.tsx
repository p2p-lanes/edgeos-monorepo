import { Loader } from "@/components/ui/Loader"

/**
 * Route-level loading state for portal pages reached with `router.push`
 * (sidebar), which otherwise leave the previous page on screen until the
 * server answers. Same spinner the pages show while their data loads, so it
 * hands over to them without a jump. It fades in after a short delay, so a
 * navigation that resolves at once shows no spinner flash.
 */
export function RouteLoader() {
  return (
    <div className="h-full w-full animate-[auth-fade-in_200ms_ease-out_150ms_both]">
      <Loader />
    </div>
  )
}
