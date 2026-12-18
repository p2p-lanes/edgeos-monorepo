import { describe, expect, it } from "vitest"
import type { Resource } from "@/types/resources"
import {
  openableResourcePaths,
  PROFILE_PATH,
  sidebarPrefetchPaths,
} from "./sidebarPrefetch"

describe("sidebarPrefetchPaths", () => {
  it("keeps routes of the active gathering and the profile", () => {
    expect(
      sidebarPrefetchPaths(
        [
          "/portal/summit",
          "/portal/summit/orders",
          "/portal/summit/events?flow=flow-1",
          PROFILE_PATH,
        ],
        "summit",
        "/portal/summit/passes",
      ),
    ).toEqual([
      "/portal/summit",
      "/portal/summit/orders",
      "/portal/summit/events?flow=flow-1",
      PROFILE_PATH,
    ])
  })

  it("drops external links, other gatherings and routes outside a gathering", () => {
    expect(
      sidebarPrefetchPaths(
        [
          "https://example.com/stay",
          "//example.com/stay",
          "/portal/other/orders",
          "/portal/summit-2026/orders",
          "/portal/agentic-access",
          "/checkout/summit/attendee",
          undefined,
        ],
        "summit",
        "/portal/summit",
      ),
    ).toEqual([])
  })

  it("drops the page already open, ignoring its query, and repeats", () => {
    expect(
      sidebarPrefetchPaths(
        [
          "/portal/summit/overview?flow=flow-1",
          "/portal/summit/orders",
          "/portal/summit/orders",
        ],
        "summit",
        "/portal/summit/overview",
      ),
    ).toEqual(["/portal/summit/orders"])
  })

  it("prefetches nothing without an active gathering", () => {
    expect(sidebarPrefetchPaths([PROFILE_PATH], undefined, "/portal")).toEqual(
      [],
    )
  })
})

describe("openableResourcePaths", () => {
  it("returns active items and sub-items, skipping hidden sub-items", () => {
    const resources: Resource[] = [
      { name: "Soon", status: "soon", path: "/portal/summit/soon" },
      { name: "Orders", status: "active", path: "/portal/summit/orders" },
      {
        name: "Events",
        status: "active",
        path: "/portal/summit/events",
        children: [
          {
            name: "Tracks",
            status: "active",
            path: "/portal/summit/events/tracks",
          },
          {
            name: "Venues",
            status: "active",
            path: "/portal/summit/events/venues",
          },
          { name: "Off", status: "disabled", path: "/portal/summit/off" },
        ],
      },
    ]

    expect(openableResourcePaths(resources, ["venues"])).toEqual([
      "/portal/summit/orders",
      "/portal/summit/events",
      "/portal/summit/events/tracks",
    ])
  })
})
