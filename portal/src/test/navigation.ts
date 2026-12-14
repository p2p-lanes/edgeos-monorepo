/**
 * Builders for `next/navigation` mocks. `vi.mock` factories are hoisted above
 * imports, so load this module inside the factory:
 *
 *   vi.mock("next/navigation", async () => {
 *     const { createRouterMock } = await import("@/test/navigation")
 *     return { useRouter: () => createRouterMock({ replace: mockReplace }) }
 *   })
 */
import { vi } from "vitest"

type RouterMethod =
  | "push"
  | "replace"
  | "back"
  | "forward"
  | "refresh"
  | "prefetch"

/**
 * A full App Router instance whose methods are fresh `vi.fn()`s; pass the
 * spies a test asserts on as overrides.
 */
export function createRouterMock(
  overrides: Partial<Record<RouterMethod, (...args: never[]) => unknown>> = {},
) {
  return {
    push: vi.fn(),
    replace: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn(),
    ...overrides,
  }
}
