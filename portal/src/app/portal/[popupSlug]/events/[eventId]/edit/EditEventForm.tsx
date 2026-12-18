"use client"

import { utcToLocalTzNaive } from "@edgeos/shared-events"
import { MarkdownEditor } from "@edgeos/shared-form-ui"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useMemo } from "react"
import { useTranslation } from "react-i18next"
import { toast } from "sonner"

import {
  ApiError,
  type EventPublic,
  EventsService,
  type EventUpdate,
  GroupsService,
  type TrackPublic,
  TracksService,
} from "@/client"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { currentHumanQueryOptions } from "@/hooks/currentHumanQuery"
import { queryKeys } from "@/lib/query-keys"
import { CollaboratorsField } from "../../components/CollaboratorsField"
import { EventScheduleFields } from "../../components/EventScheduleFields"
import { HostDisplayField } from "../../components/HostDisplayField"
import { VenueDayScheduleDialog } from "../../components/VenueDayScheduleDialog"
import { VisibilityHint } from "../../components/VisibilityHint"
import {
  formatDateKeyInTz,
  formatHhmmInTz,
  useEventScheduling,
} from "../../lib/useEventScheduling"
import {
  useEventTimezone,
  usePortalEventSettings,
} from "../../lib/useEventTimezone"
import { usePopupWindow } from "../../lib/usePopupWindow"
import { useVenueAvailability } from "../../lib/useVenueAvailability"
import { CapacityField } from "./sections/CapacityField"
import { CoverImageField } from "./sections/CoverImageField"
import { FormFooter } from "./sections/FormFooter"
import { FormHeader } from "./sections/FormHeader"
import { TopicTagsField } from "./sections/TopicTagsField"
import { TrackField } from "./sections/TrackField"
import { VenueSection } from "./sections/VenueSection"
import { VisibilityField } from "./sections/VisibilityField"
import { useEditEventForm } from "./useEditEventForm"

interface EditEventFormProps {
  event: EventPublic
  occurrenceStart: string | null
  editScope: "series" | "occurrence"
  popupId: string
  citySlug: string
  cityName: string
  cityStartDate?: string | null
  cityEndDate?: string | null
}

export function EditEventForm({
  event,
  occurrenceStart,
  editScope,
  popupId,
  citySlug,
  cityName,
  cityStartDate,
  cityEndDate,
}: EditEventFormProps) {
  const { t } = useTranslation()
  const router = useRouter()
  const queryClient = useQueryClient()

  // Current human is used by the "Use my name" quick-fill on the Displayed
  // host field. Matches the same query used elsewhere in the portal for
  // ownership checks, so the cache is shared.
  const { data: currentHuman } = useQuery(currentHumanQueryOptions())
  const currentHumanName =
    [currentHuman?.first_name, currentHuman?.last_name]
      .filter(Boolean)
      .join(" ")
      .trim() ||
    currentHuman?.email ||
    ""

  const { timezone } = useEventTimezone(popupId)
  const displayTz = timezone || "UTC"

  const { data: settings } = usePortalEventSettings(popupId)

  const { isDateOutsidePopupWindow, popupWindowHint } = usePopupWindow({
    startDate: cityStartDate,
    endDate: cityEndDate,
  })

  const { data: tracksData } = useQuery({
    queryKey: ["portal-tracks", popupId],
    queryFn: () =>
      TracksService.listPortalTracks({ popupId: popupId, limit: 200 }),
    enabled: !!popupId,
  })
  const tracks: TrackPublic[] = tracksData?.results ?? []

  const form = useEditEventForm(event)

  const { data: myGroupsData } = useQuery({
    queryKey: queryKeys.groups.privateEventOptions(popupId ?? ""),
    queryFn: () => GroupsService.listMyGroups({ limit: 100 }),
    enabled: form.visibility === "private" && !!popupId,
    staleTime: 60_000,
  })
  const eligibleGroups = (myGroupsData?.results ?? []).filter(
    (g) =>
      g.enable_private_events === true && (!popupId || g.popup_id === popupId),
  )

  // Derive initial scheduling values from `event`. Memoised so the lazy
  // initialisers inside `useEventScheduling` only run once per mount.
  // `key={event.id}` on the parent forces a remount when navigating between
  // events, so depending on event.id is unnecessary here.
  const initialSchedule = useMemo(() => {
    const eventTz = event.timezone || displayTz
    const startDate = new Date(
      editScope === "occurrence"
        ? (occurrenceStart ?? event.start_time)
        : event.start_time,
    )
    // Occurrences share the master's duration. Not clamped: a stored range
    // that is empty or reversed surfaces as a duration error to fix, rather
    // than silently becoming a 1-minute event.
    const masterDuration =
      new Date(event.end_time).getTime() - new Date(event.start_time).getTime()
    const minutes = Math.round(masterDuration / 60_000)
    return {
      initialDateStr: formatDateKeyInTz(startDate, eventTz),
      initialTimeStr: formatHhmmInTz(startDate, eventTz),
      initialDurationMinutes: minutes,
    }
  }, [
    event.timezone,
    event.start_time,
    event.end_time,
    displayTz,
    occurrenceStart,
    editScope,
  ])

  const {
    dateStr,
    setDateStr,
    timeStr,
    setTimeStr,
    durationDraft,
    setDurationDraft,
    startIso,
    endIso,
    durationMinutes,
  } = useEventScheduling({
    displayTz,
    initialDateStr: initialSchedule.initialDateStr,
    initialTimeStr: initialSchedule.initialTimeStr,
    initialDurationMinutes: initialSchedule.initialDurationMinutes,
  })

  const isCustomLocation = form.venueId === "__custom__"
  const isMeeting = form.venueId === "__meeting__"
  // The id of an actual venue — empty for the sentinel options (meeting /
  // custom location).
  const realVenueId = isCustomLocation || isMeeting ? "" : form.venueId

  const {
    venues,
    selectedVenue,
    isVenueClosedOnDay,
    selectedDateIsClosed,
    startOptions,
    nearbyStartOptions,
    withinOpenHours,
    availability,
    availabilityData,
    effectiveBookingMode,
  } = useVenueAvailability({
    popupId,
    venueId: realVenueId,
    dateStr,
    displayTz,
    startIso,
    endIso,
    durationMinutes,
    excludeEventId: event.id,
    // Changing the venue keeps the user's saved schedule. Availability is
    // still re-checked against the new venue (conflict check,
    // withinOpenHours, selectedDateIsClosed all key off venueId) and
    // surfaced as warnings.
  })

  const updateMutation = useMutation({
    mutationFn: async ({ payload }: { payload: EventUpdate }) => {
      const targetId =
        editScope === "occurrence" && occurrenceStart
          ? (
              await EventsService.detachPortalOccurrence({
                eventId: event.id,
                requestBody: { occurrence_start: occurrenceStart },
              })
            ).id
          : event.id
      return EventsService.updatePortalEvent({
        eventId: targetId,
        requestBody: payload,
      })
    },
    onSuccess: (updatedEvent) => {
      toast.success(t("events.form.event_updated_success"))
      queryClient.invalidateQueries({ queryKey: ["portal-event"] })
      queryClient.invalidateQueries({ queryKey: ["portal-events"] })
      router.push(`/portal/${citySlug}/events/${updatedEvent.id}`)
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? ((err.body as { detail?: string })?.detail ?? err.message)
          : (err as Error).message
      toast.error(msg)
    },
  })

  const venueMaxCapacity = selectedVenue?.capacity ?? null
  const venueDisabled = selectedVenue?.booking_mode === "unbookable"
  const customLocationMissing =
    isCustomLocation &&
    (!form.customLocationName.trim() || !form.customLocationUrl.trim())
  const meetingUrlMissing = isMeeting && !form.meetingUrl.trim()

  // Show the day-schedule preview only when a real venue (not the custom-
  // location / meeting sentinels) and a day are selected.
  const showSchedule = !!realVenueId && !!dateStr

  // Clicking a free slot in the preview sets the start time. Convert the UTC
  // instant to the display-tz "HH:mm" wall-clock the time field expects.
  const handlePickScheduleTime = (isoUtc: string) => {
    setTimeStr(utcToLocalTzNaive(isoUtc, displayTz).slice(11, 16))
  }

  const canSubmit =
    !!form.title.trim() &&
    !!startIso &&
    !!endIso &&
    (!realVenueId || withinOpenHours) &&
    !customLocationMissing &&
    !meetingUrlMissing &&
    availability !== "conflict" &&
    availability !== "checking" &&
    !updateMutation.isPending

  const save = () => {
    updateMutation.mutate({
      payload: form.buildPayload(timezone || "UTC", startIso, endIso),
    })
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!canSubmit) return
    save()
  }

  const eventDetailHref = `/portal/${citySlug}/events/${event.id}`

  return (
    <div className="flex flex-col max-w-2xl mx-auto p-4 sm:p-6 space-y-5">
      <FormHeader
        backHref={eventDetailHref}
        cityName={cityName}
        timezone={timezone || ""}
      />

      <form onSubmit={handleSubmit} className="space-y-5">
        <VenueSection
          venueId={form.venueId}
          onVenueChange={form.setVenueId}
          venues={venues}
          selectedVenue={selectedVenue}
          selectedDateIsClosed={selectedDateIsClosed}
          selectedVenueLabel={event.venue_title ?? undefined}
          customLocationName={form.customLocationName}
          onCustomLocationNameChange={form.setCustomLocationName}
          customLocationUrl={form.customLocationUrl}
          onCustomLocationUrlChange={form.setCustomLocationUrl}
          effectiveBookingMode={effectiveBookingMode}
          // Venue is mandatory for events; the meeting option survives only
          // while editing an event that is already a meeting (legacy data).
          allowMeeting={!event.venue_id && !event.custom_location_name}
        />
        {customLocationMissing && (
          <p className="text-xs text-destructive">
            {t("events.form.custom_location_validation_both_required")}
          </p>
        )}

        <div className="space-y-2">
          <Label htmlFor="title">{t("events.form.title_label")}</Label>
          <Input
            id="title"
            value={form.title}
            onChange={(e) => form.setTitle(e.target.value)}
            required
          />
        </div>

        <CoverImageField coverUrl={form.coverUrl} onChange={form.setCoverUrl} />

        <EventScheduleFields
          dateStr={dateStr}
          onDateChange={setDateStr}
          isDateOutsidePopupWindow={isDateOutsidePopupWindow}
          isVenueClosedOnDay={isVenueClosedOnDay}
          popupWindowHint={popupWindowHint}
          timeStr={timeStr}
          onTimeChange={setTimeStr}
          durationDraft={durationDraft}
          onDurationChange={setDurationDraft}
          startIso={startIso}
          timeZone={displayTz}
          venueId={realVenueId}
          withinOpenHours={withinOpenHours}
          availability={availability}
          availabilityLoaded={!!availabilityData}
          startOptionsCount={startOptions.length}
          nearbyStartOptions={nearbyStartOptions}
          onSuggestionPick={setTimeStr}
          disabled={venueDisabled}
        />

        {showSchedule && (
          <VenueDayScheduleDialog
            availability={availabilityData}
            timezone={displayTz}
            dayKey={dateStr}
            proposedStartIso={startIso || null}
            proposedEndIso={endIso || null}
            onPickTime={handlePickScheduleTime}
          />
        )}

        <VisibilityField
          value={form.visibility}
          onChange={form.handleVisibilityChange}
          groupId={form.groupId}
          onGroupChange={form.setGroupId}
          eligibleGroups={eligibleGroups}
        />

        <HostDisplayField
          value={form.hostDisplayName}
          onChange={form.setHostDisplayName}
          onHostIdChange={form.setHostId}
          currentUserName={currentHumanName}
          popupName={cityName}
          popupId={popupId}
        />

        <CollaboratorsField
          value={form.collaboratorIds}
          onChange={form.setCollaboratorIds}
          popupId={popupId}
          initialCollaborators={event.collaborators ?? undefined}
        />

        <div className="space-y-2">
          <Label htmlFor="desc">{t("events.form.description_label")}</Label>
          <MarkdownEditor
            id="desc"
            value={form.content}
            onChange={form.setContent}
          />
        </div>

        <CapacityField
          value={form.maxParticipants}
          onChange={form.setMaxParticipants}
          venueMaxCapacity={venueMaxCapacity}
        />

        <TopicTagsField
          allowedTags={settings?.allowed_tags}
          value={form.tags}
          onChange={form.setTags}
        />

        {isMeeting && (
          <div className="space-y-2">
            <Label htmlFor="meeting">
              {t("events.form.meeting_url_label")}
              <span className="text-destructive ml-0.5">*</span>
            </Label>
            <Input
              id="meeting"
              type="url"
              required
              value={form.meetingUrl}
              onChange={(e) => form.setMeetingUrl(e.target.value)}
              placeholder={t("events.form.meeting_url_placeholder")}
            />
            {meetingUrlMissing && (
              <p className="text-xs text-destructive">
                {t("events.form.meeting_url_required")}
              </p>
            )}
          </div>
        )}

        <TrackField
          tracks={tracks}
          value={form.trackId}
          onChange={form.setTrackId}
        />

        <FormFooter
          onCancel={() => router.push(eventDetailHref)}
          canSubmit={canSubmit}
          isSubmitting={updateMutation.isPending}
        />
        <VisibilityHint value={form.visibility} />
      </form>
    </div>
  )
}
