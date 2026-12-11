import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { ApplicationsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { useCityProvider } from "@/providers/cityProvider"
import type { AttendeeDirectory } from "@/types/Attendee"

// The backend answers 403 when the caller holds no active ticket and no
// accepted application in this popup.
export const isDirectoryAccessDenied = (error: unknown): boolean =>
  typeof error === "object" &&
  error !== null &&
  (error as { status?: unknown }).status === 403

const useGetData = () => {
  const { getCity } = useCityProvider()
  const city = getCity()
  const attendeeDirectoryEnabled =
    city?.takes_applications !== false &&
    (city?.show_attendee_directory ?? false)
  const [currentPage, setCurrentPage] = useState<number>(1)
  const [pageSize, setPageSize] = useState<number>(10)

  const [searchQuery, setSearchQuery] = useState<string>("")
  const [activeSearch, setActiveSearch] = useState<string>("")

  // Debounce searchQuery → activeSearch. Only resets pagination when the
  // search term itself changes, so page navigation stays stable.
  useEffect(() => {
    if (searchQuery === activeSearch) return
    const timeoutId = setTimeout(() => {
      setActiveSearch(searchQuery)
      setCurrentPage(1)
    }, 300)
    return () => clearTimeout(timeoutId)
  }, [searchQuery, activeSearch])

  const {
    data,
    isLoading: loading,
    error,
  } = useQuery({
    queryKey: [
      ...queryKeys.attendees.directory(city?.id ?? ""),
      { hideEmptyRows: true },
      currentPage,
      pageSize,
      activeSearch,
    ],
    queryFn: async () => {
      const result = await ApplicationsService.listAttendeesDirectory({
        popupId: city!.id,
        skip: (currentPage - 1) * pageSize,
        limit: pageSize,
        q: activeSearch || undefined,
        hideEmptyRows: true,
      })
      return {
        items: result.results as AttendeeDirectory[],
        total: result.paging.total,
      }
    },
    enabled: !!city?.id && attendeeDirectoryEnabled,
    // Keep the previous page's data (including total) while the next page
    // loads, so the page count never collapses to 0 mid-navigation.
    placeholderData: keepPreviousData,
    // Eligibility does not change between retries.
    retry: (failureCount, err) =>
      !isDirectoryAccessDenied(err) && failureCount < 3,
  })

  const handlePageChange = (page: number) => {
    setCurrentPage(page)
  }

  const handlePageSizeChange = (size: number) => {
    setPageSize(size)
    setCurrentPage(1)
  }

  return {
    attendees: data?.items ?? [],
    loading,
    totalAttendees: data?.total ?? 0,
    currentPage,
    pageSize,
    handlePageChange,
    handlePageSizeChange,
    searchQuery,
    setSearchQuery,
    attendeeDirectoryEnabled,
    accessDenied: isDirectoryAccessDenied(error),
  }
}

export default useGetData
