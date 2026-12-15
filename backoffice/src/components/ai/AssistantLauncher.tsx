import { Sparkles } from "lucide-react"
import { type ComponentProps, useState } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import type { AIAssistant as AIAssistantComponent } from "./AIAssistant"

// The "Ask EdgeOS" button. Shared by the launcher below and by the assistant
// itself, which shows it again whenever the panel is closed.
export function AssistantLauncherButton(props: ComponentProps<typeof Button>) {
  return (
    <Button
      variant="outline"
      size="sm"
      className="gap-2 bg-card"
      aria-label="Ask EdgeOS"
      aria-expanded={false}
      aria-controls="edgeos-assistant-panel"
      {...props}
    >
      <Sparkles className="text-primary" />
      <span className="hidden lg:inline">Ask EdgeOS</span>
    </Button>
  )
}

const loadAssistant = () => import("./AIAssistant")

/**
 * Renders the launcher without the assistant: the panel (chat, AI SDK,
 * markdown, tool renderers) is downloaded on first use, or ahead of it when
 * the pointer or focus reaches the button. Once loaded it mounts already
 * open and from then on behaves exactly like before, launcher included.
 */
export function AssistantLauncher() {
  const [Assistant, setAssistant] = useState<
    typeof AIAssistantComponent | null
  >(null)
  const [loading, setLoading] = useState(false)

  if (Assistant) return <Assistant defaultOpen />

  const prefetch = () => {
    loadAssistant().catch(() => {
      // Ignored: opening retries the download and reports the failure.
    })
  }

  const open = () => {
    if (loading) return
    setLoading(true)
    loadAssistant()
      .then((module) => setAssistant(() => module.AIAssistant))
      .catch(() => {
        toast.error("Could not load the assistant", {
          description: "Check your connection and try again.",
        })
      })
      .finally(() => setLoading(false))
  }

  return (
    <AssistantLauncherButton
      onClick={open}
      onPointerEnter={prefetch}
      onFocus={prefetch}
      aria-busy={loading || undefined}
    />
  )
}
