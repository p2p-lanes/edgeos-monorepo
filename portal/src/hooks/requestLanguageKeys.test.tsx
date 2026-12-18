/**
 * A language switch while a request is still out must never file one
 * language's answer under the other's key.
 */
import { act, renderHook, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { CancelablePromise, FormFieldsService, PopupsService } from "@/client"
import { setActiveRequestLanguage } from "@/lib/language-storage"
import { createQueryWrapper, createTestQueryClient } from "@/test/query"
import {
  applicationSchemaQueryOptions,
  useApplicationSchema,
} from "./useApplicationSchema"
import { portalPopupsQueryOptions, usePopupsQuery } from "./useGetPopups"

vi.mock("@/hooks/useIsAuthenticated", () => ({
  useIsAuthenticated: () => true,
}))

type Pending<T> = Map<string, (value: T) => void>

function deferredByLanguage<T>(pending: Pending<T>) {
  return ({ acceptLanguage }: { acceptLanguage?: string }) =>
    new CancelablePromise<T>((resolve) => {
      pending.set(acceptLanguage ?? "none", resolve)
    })
}

const schema = (label: string) => ({
  base_fields: { first_name: { type: "text", label } },
  custom_fields: {},
  sections: [],
})

beforeEach(() => {
  vi.restoreAllMocks()
  setActiveRequestLanguage("en")
})
afterEach(() => setActiveRequestLanguage(null))

it("keeps a schema prefetched in English out of the Spanish entry", async () => {
  const client = createTestQueryClient()
  const pending: Pending<unknown> = new Map()
  const fetchSchema = vi
    .spyOn(FormFieldsService, "getPortalApplicationSchema")
    .mockImplementation(deferredByLanguage(pending) as never)

  // Hover prefetch in English, still out when the person switches language.
  void client.prefetchQuery(
    applicationSchemaQueryOptions("popup-1", "flow-1", "en"),
  )
  act(() => setActiveRequestLanguage("es"))
  const { result } = renderHook(
    () => useApplicationSchema("popup-1", "flow-1"),
    { wrapper: createQueryWrapper(client) },
  )
  await waitFor(() => expect(pending.has("es")).toBe(true))

  act(() => pending.get("en")?.(schema("First name")))
  act(() => pending.get("es")?.(schema("Nombre")))

  await waitFor(() =>
    expect(result.current.data?.base_fields.first_name?.label).toBe("Nombre"),
  )
  expect(
    client.getQueryData(
      applicationSchemaQueryOptions("popup-1", "flow-1", "en").queryKey,
    ),
  ).toEqual(schema("First name"))
  expect(fetchSchema).toHaveBeenCalledWith(
    expect.objectContaining({ acceptLanguage: "es" }),
  )
})

it("keeps the form on screen while the switched-to language loads", async () => {
  const client = createTestQueryClient()
  const pending: Pending<unknown> = new Map()
  vi.spyOn(FormFieldsService, "getPortalApplicationSchema").mockImplementation(
    deferredByLanguage(pending) as never,
  )
  const { result } = renderHook(
    () => useApplicationSchema("popup-1", "flow-1"),
    { wrapper: createQueryWrapper(client) },
  )
  await waitFor(() => expect(pending.has("en")).toBe(true))
  act(() => pending.get("en")?.(schema("First name")))
  await waitFor(() => expect(result.current.data).toBeDefined())

  act(() => setActiveRequestLanguage("es"))

  await waitFor(() => expect(pending.has("es")).toBe(true))
  expect(result.current.isPlaceholderData).toBe(true)
  expect(result.current.data?.base_fields.first_name?.label).toBe("First name")
})

it("keeps popups listed in English out of the Spanish list", async () => {
  const client = createTestQueryClient()
  const pending: Pending<unknown> = new Map()
  vi.spyOn(PopupsService, "listPortalPopups").mockImplementation(
    deferredByLanguage(pending) as never,
  )
  const popup = (name: string) => ({
    id: "popup-1",
    slug: "summit",
    name,
    start_date: null,
    status: "active",
  })

  void client.prefetchQuery(portalPopupsQueryOptions("en"))
  act(() => setActiveRequestLanguage("es"))
  const { result } = renderHook(() => usePopupsQuery(), {
    wrapper: createQueryWrapper(client),
  })
  await waitFor(() => expect(pending.has("es")).toBe(true))

  act(() => pending.get("en")?.([popup("Summit")] as never))
  act(() => pending.get("es")?.([popup("Cumbre")] as never))

  await waitFor(() =>
    expect(result.current.data?.map((p) => p.name)).toEqual(["Cumbre"]),
  )
  expect(
    client
      .getQueryData(portalPopupsQueryOptions("en").queryKey)
      ?.map((p) => p.name),
  ).toEqual(["Summit"])
})
