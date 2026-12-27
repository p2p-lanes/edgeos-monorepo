import { act, fireEvent, render, renderHook } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import {
  HISTORY_COALESCE_WINDOW_MS,
  MAX_THEME_HISTORY,
  useThemeHistory,
  useThemeHistoryShortcuts,
} from "./useThemeHistory"

describe("useThemeHistory", () => {
  it("tracks undo/redo transitions and clears redo branch on new edit", () => {
    const { result } = renderHook(() =>
      useThemeHistory({ colors: { primary_color: "#111111" } }),
    )

    expect(result.current.canUndo).toBe(false)
    expect(result.current.canRedo).toBe(false)

    act(() => {
      result.current.set({ colors: { primary_color: "#222222" } })
    })
    act(() => {
      result.current.set({ colors: { primary_color: "#333333" } })
    })

    expect(result.current.present.colors?.primary_color).toBe("#333333")
    expect(result.current.canUndo).toBe(true)
    expect(result.current.canRedo).toBe(false)

    act(() => {
      result.current.undo()
    })
    expect(result.current.present.colors?.primary_color).toBe("#222222")
    expect(result.current.canRedo).toBe(true)

    act(() => {
      result.current.redo()
    })
    expect(result.current.present.colors?.primary_color).toBe("#333333")
    expect(result.current.canRedo).toBe(false)

    act(() => {
      result.current.undo()
    })
    act(() => {
      result.current.set({ colors: { primary_color: "#444444" } })
    })
    expect(result.current.present.colors?.primary_color).toBe("#444444")
    expect(result.current.canRedo).toBe(false)
  })

  it("ignores no-op edits with identical content", () => {
    const { result } = renderHook(() =>
      useThemeHistory({ colors: { primary_color: "#111111" } }),
    )

    act(() => {
      result.current.set({ colors: { primary_color: "#111111" } })
    })

    expect(result.current.canUndo).toBe(false)
    expect(result.current.historyLength).toBe(0)
  })

  it("caps history length at 50 entries", () => {
    const { result } = renderHook(() => useThemeHistory({}))

    act(() => {
      for (let i = 1; i <= 65; i++) {
        const hex = `#${i.toString(16).padStart(6, "0")}`
        result.current.set({ colors: { primary_color: hex } })
      }
    })

    expect(result.current.historyLength).toBe(MAX_THEME_HISTORY)
    expect(MAX_THEME_HISTORY).toBe(50)
  })

  it("resets past and future stacks cleanly", () => {
    const { result } = renderHook(() => useThemeHistory({}))
    act(() => {
      result.current.set({ preset: "midnight_neon" })
    })
    expect(result.current.canUndo).toBe(true)

    act(() => {
      result.current.reset({ preset: "clean_studio" })
    })
    expect(result.current.present.preset).toBe("clean_studio")
    expect(result.current.canUndo).toBe(false)
    expect(result.current.canRedo).toBe(false)
  })

  it("coalesces rapid edits sharing the same mergeKey within the coalesce window", () => {
    vi.useFakeTimers()
    try {
      const { result } = renderHook(() =>
        useThemeHistory({ colors: { primary_color: "#000000" } }),
      )

      act(() => {
        result.current.set(
          { colors: { primary_color: "#111111" } },
          { mergeKey: "color:Primary" },
        )
      })
      vi.advanceTimersByTime(100)
      act(() => {
        result.current.set(
          { colors: { primary_color: "#222222" } },
          { mergeKey: "color:Primary" },
        )
      })
      vi.advanceTimersByTime(100)
      act(() => {
        result.current.set(
          { colors: { primary_color: "#333333" } },
          { mergeKey: "color:Primary" },
        )
      })

      // All three rapid updates collapse into a single undo entry
      expect(result.current.historyLength).toBe(1)
      expect(result.current.present.colors?.primary_color).toBe("#333333")

      // A pause longer than the window pushes a new entry
      vi.advanceTimersByTime(HISTORY_COALESCE_WINDOW_MS + 50)
      act(() => {
        result.current.set(
          { colors: { primary_color: "#444444" } },
          { mergeKey: "color:Primary" },
        )
      })
      expect(result.current.historyLength).toBe(2)

      // Different mergeKey pushes immediately
      act(() => {
        result.current.set(
          { colors: { primary_color: "#444444", accent_color: "#555555" } },
          { mergeKey: "color:Accent" },
        )
      })
      expect(result.current.historyLength).toBe(3)

      // Undoing back past the coalesced burst restores the original #000000
      act(() => {
        result.current.undo()
        result.current.undo()
        result.current.undo()
      })
      expect(result.current.present.colors?.primary_color).toBe("#000000")
    } finally {
      vi.useRealTimers()
    }
  })

  it("wires Cmd/Ctrl+Z and Cmd/Ctrl+Shift+Z keyboard shortcuts outside inputs", () => {
    function Harness() {
      const history = useThemeHistory({ colors: { primary_color: "#111111" } })
      useThemeHistoryShortcuts(history.undo, history.redo, true)
      return (
        <div>
          <span data-testid="color">
            {history.present.colors?.primary_color}
          </span>
          <button
            type="button"
            onClick={() =>
              history.set({ colors: { primary_color: "#999999" } })
            }
          >
            Mutate
          </button>
          <input aria-label="Text field" />
        </div>
      )
    }

    const { getByTestId, getByRole } = render(<Harness />)
    fireEvent.click(getByRole("button", { name: "Mutate" }))
    expect(getByTestId("color").textContent).toBe("#999999")

    // Inside an input, Cmd+Z should NOT hijack native text undo
    const input = getByRole("textbox", { name: "Text field" })
    fireEvent.keyDown(input, { key: "z", metaKey: true })
    expect(getByTestId("color").textContent).toBe("#999999")

    // Outside inputs, Cmd+Z undoes and Cmd+Shift+Z redoes
    fireEvent.keyDown(window, { key: "z", metaKey: true })
    expect(getByTestId("color").textContent).toBe("#111111")

    fireEvent.keyDown(window, { key: "z", metaKey: true, shiftKey: true })
    expect(getByTestId("color").textContent).toBe("#999999")
  })
})
