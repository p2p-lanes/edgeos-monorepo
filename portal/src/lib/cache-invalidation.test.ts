import { expect, it } from "vitest"
import { humanPaymentsQueryOptions } from "@/hooks/useHumanPaymentsQuery"
import { invalidateMyGroups } from "@/lib/group-invalidation"
import { invalidatePaymentData } from "@/lib/payment-invalidation"
import { queryKeys } from "@/lib/query-keys"
import { createTestQueryClient } from "@/test/query"

function seed(keys: ReadonlyArray<readonly unknown[]>) {
  const client = createTestQueryClient()
  for (const key of keys) client.setQueryData(key, [])
  const invalidated = (key: readonly unknown[]) =>
    client.getQueryState(key)?.isInvalidated ?? false
  return { client, invalidated }
}

it("marks every payments list stale after a payment, whatever its page", async () => {
  const passes = humanPaymentsQueryOptions("popup-1").queryKey
  const smallPage = humanPaymentsQueryOptions("popup-1", { limit: 50 }).queryKey
  const otherPopup = humanPaymentsQueryOptions("popup-2").queryKey
  const purchases = queryKeys.purchases.byPopup("popup-1")
  const applications = queryKeys.applications.mine()
  const otherPurchases = queryKeys.purchases.byPopup("popup-2")
  const { client, invalidated } = seed([
    passes,
    smallPage,
    otherPopup,
    purchases,
    applications,
    otherPurchases,
  ])

  await invalidatePaymentData(client, "popup-1")

  expect(
    [passes, smallPage, otherPopup, purchases, applications].map(invalidated),
  ).toEqual([true, true, true, true, true])
  expect(invalidated(otherPurchases)).toBe(false)
})

it("marks both group lists stale, the private-event picker included", async () => {
  const mine = queryKeys.groups.mine()
  const picker = queryKeys.groups.privateEventOptions("popup-1")
  const { client, invalidated } = seed([mine, picker])

  await invalidateMyGroups(client)

  expect(invalidated(mine)).toBe(true)
  expect(invalidated(picker)).toBe(true)
})
