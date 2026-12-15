import { useQuery } from "@tanstack/react-query"
import { ProductsService } from "@/client"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { queryKeys } from "@/lib/query-keys"
import type { ProductsPass } from "@/types/Products"

export interface ProductsQueryOptions {
  /**
   * Keep the catalog fresh while it is on screen: refetch on mount and every
   * 30 s, so stock and prices move under a buyer mid-purchase. Only purchase
   * flows need this; elsewhere the query uses the client's default
   * staleness and never polls.
   */
  live?: boolean
}

export function useProductsQuery(
  popupId: string | null,
  salesFlowId?: string | null,
  enabled = true,
  { live = false }: ProductsQueryOptions = {},
) {
  const isAuthenticated = useIsAuthenticated()
  return useQuery({
    queryKey: queryKeys.products.byPopup(popupId ?? "", salesFlowId),
    queryFn: async (): Promise<ProductsPass[]> => {
      const result = await ProductsService.listPortalProducts({
        popupId: popupId!,
        salesFlowId: salesFlowId ?? undefined,
      })
      return result.results.map((p) => ({
        ...p,
        price: Number(p.price),
        compare_price: p.compare_price ? Number(p.compare_price) : null,
        category: p.category ?? "other",
      }))
    },
    enabled: enabled && !!popupId && isAuthenticated,
    ...(live ? { staleTime: 0, refetchInterval: 30_000 } : {}),
  })
}
