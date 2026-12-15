import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { createRouter, RouterProvider } from "@tanstack/react-router"
import { lazy, StrictMode, Suspense } from "react"
import ReactDOM from "react-dom/client"
import { ApiError, OpenAPI } from "./client"
import { ThemeProvider } from "./components/theme-provider"
import { Toaster } from "./components/ui/sonner"
import "./index.css"
import { routeTree } from "./routeTree.gen"

OpenAPI.BASE = import.meta.env.VITE_API_URL
OpenAPI.TOKEN = async () => {
  return localStorage.getItem("access_token") || ""
}

// Add X-Tenant-Id header for superadmin tenant context using request interceptor
// This ensures the header is added fresh on every request
OpenAPI.interceptors.request.use((config) => {
  const tenantId = localStorage.getItem("workspace_tenant_id")
  if (tenantId) {
    config.headers = {
      ...config.headers,
      "X-Tenant-Id": tenantId,
    }
  }
  return config
})

const handleApiError = (error: Error) => {
  if (error instanceof ApiError && error.status === 401) {
    localStorage.removeItem("access_token")
    if (window.location.pathname !== "/login") {
      router.navigate({ to: "/login" })
    }
  }
  // Don't redirect on 403 - it could mean tenant not selected (superadmin)
  // Let the UI handle showing the tenant selector
}
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30 * 1000,
    },
  },
  queryCache: new QueryCache({
    onError: handleApiError,
  }),
  mutationCache: new MutationCache({
    onError: handleApiError,
  }),
})

const router = createRouter({
  routeTree,
  // Fetch a route's code (and run its loader) when a link is hovered or
  // focused, so the click usually finds the chunk already downloaded.
  defaultPreload: "intent",
})
declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router
  }
}

const TanStackRouterDevtools = import.meta.env.PROD
  ? () => null
  : lazy(() =>
      import("@tanstack/react-router-devtools").then((m) => ({
        default: m.TanStackRouterDevtools,
      })),
    )

ReactDOM.createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* Light by default: matches the edgeos.world paper aesthetic so product
        screenshots/videos stay on-brand. Stored preference still wins. */}
    <ThemeProvider defaultTheme="light" storageKey="vite-ui-theme">
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
        <Suspense>
          <TanStackRouterDevtools router={router} position="bottom-right" />
        </Suspense>
        <Toaster richColors closeButton />
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
