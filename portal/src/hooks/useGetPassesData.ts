import { useCityProvider } from "@/providers/cityProvider"
import { useProductsQuery } from "./useProductsQuery"

const useGetPassesData = (salesFlowId?: string | null, enabled = true) => {
  const { getCity } = useCityProvider()
  const city = getCity()
  const {
    data: products = [],
    isLoading: loading,
    refetch,
  } = useProductsQuery(city ? String(city.id) : null, salesFlowId, enabled, {
    // A sales flow in scope means a purchase is under way: keep stock live.
    live: salesFlowId != null,
  })

  return { products, loading, refreshProductsData: refetch }
}

export default useGetPassesData
