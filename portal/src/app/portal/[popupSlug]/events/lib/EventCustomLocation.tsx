import { Home } from "lucide-react"
import { useTranslation } from "react-i18next"

interface EventCustomLocationProps {
  name: string
  url?: string | null
}

/** A place typed by hand. Past events can have one without a map link. */
export function EventCustomLocation({ name, url }: EventCustomLocationProps) {
  const { t } = useTranslation()
  const icon = (
    <div className="h-8 w-8 rounded-lg bg-muted flex items-center justify-center shrink-0">
      <Home className="h-4 w-4 text-muted-foreground" />
    </div>
  )

  if (!url) {
    return (
      <div className="flex items-center gap-2.5 pr-36">
        {icon}
        <p className="min-w-0 text-sm font-medium truncate">{name}</p>
      </div>
    )
  }

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={t("events.detail.open_in_maps")}
      className="group flex items-center gap-2.5 pr-36 -mx-2 px-2 py-1.5 rounded-md hover:bg-muted/50 transition-colors"
    >
      {icon}
      <div className="min-w-0">
        <p className="text-sm font-medium truncate group-hover:underline">
          {name}
        </p>
      </div>
    </a>
  )
}
