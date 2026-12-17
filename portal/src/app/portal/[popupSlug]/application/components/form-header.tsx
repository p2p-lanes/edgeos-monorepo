"use client"

import { CalendarDays, MapPin } from "lucide-react"
import Image from "next/image"
import { formatDateRange } from "@/helpers/dates"
import { imageOptimization } from "@/lib/image-optimization"
import { useCityProvider } from "@/providers/cityProvider"

const POPUP_DATE_FORMAT: Intl.DateTimeFormatOptions = {
  day: "numeric",
  month: "long",
  year: "numeric",
}

export function FormHeader() {
  const { getCity } = useCityProvider()
  const city = getCity()

  if (!city) return null

  const dateRange = formatDateRange(
    city.start_date,
    city.end_date,
    POPUP_DATE_FORMAT,
  )

  return (
    <div className="flex flex-col md:flex-row gap-6">
      {city.image_url ? (
        <div className="relative flex h-48 w-full items-center md:h-auto md:min-h-[190px] md:w-[20vw] md:max-w-[240px]">
          {/* contain, not cover: gathering art is often a cut-out
              illustration that must not lose its top or bottom. */}
          <Image
            src={city.image_url}
            alt={city.name}
            className="rounded-2xl object-contain"
            fill
            sizes="(max-width: 768px) 100vw, 20vw"
            {...imageOptimization(city.image_url)}
          />
        </div>
      ) : (
        <div className="flex items-center justify-center w-full md:min-h-[190px] md:w-[20vw] md:max-w-[240px] rounded-2xl bg-gradient-to-br from-neutral-200 to-neutral-300">
          <span className="text-4xl font-bold text-muted-foreground">
            {city.name?.charAt(0) ?? "?"}
          </span>
        </div>
      )}
      <div className="space-y-2">
        <h1
          data-edgeos-part="page-title"
          className="text-3xl font-bold tracking-tight text-heading"
        >
          {city.name}
        </h1>
        <p className="text-md text-heading-secondary">{city.tagline}</p>
        {city.location && (
          <div className="flex items-center text-sm text-heading-secondary mb-2">
            <MapPin className="mr-2 h-4 w-4" />
            {city.location}
          </div>
        )}
        {dateRange && (
          <div className="flex items-center text-sm text-heading-secondary mb-4">
            <CalendarDays className="mr-2 h-4 w-4" />
            {dateRange}
          </div>
        )}
      </div>
    </div>
  )
}
