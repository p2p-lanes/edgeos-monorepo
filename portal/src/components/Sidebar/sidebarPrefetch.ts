import type { Resource } from "@/types/resources"

export const PROFILE_PATH = "/portal/profile"

/** Sub-items the organiser hid in the sidebar config. */
export function isHiddenSidebarChild(
  child: Resource,
  hiddenItems: readonly string[],
): boolean {
  return hiddenItems.some((key) =>
    key === "tracks"
      ? child.path?.endsWith("/events/tracks")
      : key === "venues"
        ? child.path?.endsWith("/events/venues")
        : false,
  )
}

/** Paths of the items (and sub-items) that can be opened from the sidebar. */
export function openableResourcePaths(
  resources: readonly Resource[],
  hiddenItems: readonly string[],
): string[] {
  return resources.flatMap((resource) => [
    ...(resource.status === "active" && resource.path ? [resource.path] : []),
    ...openableResourcePaths(
      (resource.children ?? []).filter(
        (child) => !isHiddenSidebarChild(child, hiddenItems),
      ),
      hiddenItems,
    ),
  ])
}

/**
 * The sidebar destinations worth prefetching: routes of the active gathering
 * and the profile, never external links, other gatherings or the page already
 * open. Each path is returned once.
 */
export function sidebarPrefetchPaths(
  paths: readonly (string | undefined)[],
  popupSlug: string | undefined,
  currentPathname: string,
): string[] {
  if (!popupSlug) return []
  const popupRoot = `/portal/${popupSlug}`
  const result = new Set<string>()
  for (const path of paths) {
    if (!path?.startsWith("/") || path.startsWith("//")) continue
    const pathname = path.split(/[?#]/, 1)[0]
    const internal =
      pathname === PROFILE_PATH ||
      pathname === popupRoot ||
      pathname.startsWith(`${popupRoot}/`)
    if (internal && pathname !== currentPathname) result.add(path)
  }
  return [...result]
}
