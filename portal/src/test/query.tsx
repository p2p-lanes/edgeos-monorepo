/**
 * React Query helpers for tests: a client that never retries, plus a wrapper
 * and render helper built on it.
 */
import {
  type DefaultOptions,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { type RenderOptions, render } from "@testing-library/react"
import { type ReactElement, type ReactNode, useState } from "react"

/**
 * A QueryClient with retries off for queries and mutations, so a rejected
 * request fails the test immediately. Extra query/mutation defaults (for
 * example `staleTime` or `gcTime`) are merged on top.
 */
export function createTestQueryClient(
  defaultOptions: DefaultOptions = {},
): QueryClient {
  return new QueryClient({
    defaultOptions: {
      ...defaultOptions,
      queries: { retry: false, ...defaultOptions.queries },
      mutations: { retry: false, ...defaultOptions.mutations },
    },
  })
}

/**
 * A `wrapper` for render/renderHook. The client is created once, so it is
 * shared across rerenders of the same tree.
 */
export function createQueryWrapper(
  client: QueryClient = createTestQueryClient(),
) {
  return function QueryWrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>
  }
}

/**
 * A ready-made `wrapper` that gives every mounted tree its own fresh test
 * client (kept across rerenders), so no cache leaks between tests.
 */
export function TestQueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState(() => createTestQueryClient())
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

/** Renders `ui` inside a QueryClientProvider and returns the client too. */
export function renderWithQueryClient(
  ui: ReactElement,
  {
    queryClient = createTestQueryClient(),
    ...options
  }: Omit<RenderOptions, "wrapper"> & { queryClient?: QueryClient } = {},
) {
  return {
    ...render(ui, { ...options, wrapper: createQueryWrapper(queryClient) }),
    queryClient,
  }
}
