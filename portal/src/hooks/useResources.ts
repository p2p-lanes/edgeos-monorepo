import {
  CalendarDays,
  FileText,
  House,
  Link2,
  MapPin,
  ReceiptText,
  ShoppingBag,
  Ticket,
  Users,
} from "lucide-react"
import { useSearchParams } from "next/navigation"
import { useTranslation } from "react-i18next"
import { OpenClaw } from "@/components/Icons/OpenClaw"
import { buildEndedResources } from "@/hooks/endedResources"
import useAuth from "@/hooks/useAuth"
import { useCanShareReferrals } from "@/hooks/useCanShareReferrals"
import { useGatheringDoors } from "@/hooks/useGatheringDoors"
import { useHumanPopupAccess } from "@/hooks/useHumanPopupAccess"
import { usePortalDirectSalesFlows } from "@/hooks/usePortalDirectSalesFlows"
import { usePortalPrimarySalesFlow } from "@/hooks/usePortalPrimarySalesFlow"
import { usePortalSalesFlows } from "@/hooks/usePortalSalesFlows"
import { usePortalUpsaleFlows } from "@/hooks/usePortalUpsaleFlows"
import { isCalendarGranted } from "@/lib/calendar-access"
import { hasAcceptedPopupParticipation } from "@/lib/popup-participation"
import { isPopupEnded } from "@/lib/popup-status"
import { getEligiblePortalFlows } from "@/lib/portal-sales-flows"
import { useApplication } from "@/providers/applicationProvider"
import { useCityProvider } from "@/providers/cityProvider"
import type { Resource } from "@/types/resources"

export function buildDirectoryResource({
  t,
  slug,
  hasAcceptedParticipation,
  attendeeDirectoryEnabled,
}: {
  t: (key: string) => string
  slug: string | undefined
  hasAcceptedParticipation: boolean
  attendeeDirectoryEnabled: boolean
}): Resource {
  return {
    name: t("sidebar.attendee_directory"),
    icon: Users,
    status:
      hasAcceptedParticipation && attendeeDirectoryEnabled
        ? "active"
        : "hidden",
    path: `/portal/${slug}/attendees`,
    group: "community",
  }
}

// API keys reach both the events module and the attendee directory, so the
// entry sits beside them rather than under either one.
export function buildAgenticAccessResource({
  t,
  visible,
}: {
  t: (key: string, opts?: Record<string, unknown>) => string
  visible: boolean
}): Resource {
  return {
    name: t("sidebar.agentic_access", { defaultValue: "Agentic access" }),
    icon: OpenClaw,
    status: visible ? "active" : "hidden",
    path: "/portal/agentic-access",
    group: "community",
  }
}

const useResources = () => {
  const { t } = useTranslation()
  const { getCity, popupsLoaded } = useCityProvider()
  const {
    getApplicationsForPopup,
    participation,
    applicationsLoading,
    participationLoading,
  } = useApplication()
  // Which door into the gathering the sidebar is describing. It is
  // always on screen, so with two applications and no door named it
  // would have to speak for both at once with one status
  // (sdd/sales-flows-rediseno). Absent means a single application,
  // which is almost everyone.
  const flowId = useSearchParams().get("flow")
  // Flow-specific application details keep the door. Popup-scoped Passes and
  // Directory intentionally do not.
  const flowQuery = flowId ? `?flow=${flowId}` : ""
  const { user } = useAuth()
  const city = getCity()
  const popupId = city?.id ? String(city.id) : undefined
  const applicationFlows = usePortalSalesFlows(popupId).data ?? []
  const directFlows = usePortalDirectSalesFlows(popupId).data ?? []
  const upsaleFlows = usePortalUpsaleFlows(popupId).data ?? []
  const primaryFlowSlug = usePortalPrimarySalesFlow(city?.slug).data?.flow_slug
  const { doors } = useGatheringDoors(city?.id ? String(city.id) : null)
  // Named only when there is more than one way in. With a single door the
  // sidebar has nothing to disambiguate and saying its name would be noise.
  const doorName =
    doors.length > 1
      ? (doors.find((door) => door.flowId === flowId)?.name ?? null)
      : null
  const popupAccess = useHumanPopupAccess(popupId)
  const hasTicketAccess =
    popupAccess.state === "allowed" &&
    (popupAccess.source === "attendee" || popupAccess.source === "payment")
  const endedAccess = useHumanPopupAccess(
    isPopupEnded(city) && city?.id ? String(city.id) : null,
  )
  const canShareReferrals = useCanShareReferrals(popupId)

  // A hidden resource is not a denial until its initial access data resolves.
  // Use initial pending state, not background fetching, and do not wait on
  // unrelated shop/referral queries. Ended popups use the existing access gate.
  const permissionsLoading =
    !popupsLoaded ||
    (city !== null &&
      (isPopupEnded(city)
        ? endedAccess.state === "loading"
        : city.takes_applications !== false &&
          (applicationsLoading ||
            participationLoading ||
            popupAccess.state === "loading")))

  if (!city) {
    return { resources: [], doorName: null, permissionsLoading }
  }

  // What the sidebar actually branches on: whether anybody applies here. A
  // gathering can take applications through one door and sell through
  // another, so the popup's `sale_type` can no longer answer it.
  const nobodyApplies = city.takes_applications === false
  const hasCustomHome = city.custom_home_enabled === true
  const popupRoot = `/portal/${city.slug}`
  const overviewPath = hasCustomHome ? `${popupRoot}/overview` : popupRoot
  const homeResource: Resource = {
    name: t("sidebar.home"),
    icon: House,
    status: "active",
    path: popupRoot,
    group: "commerce",
  }

  if (isPopupEnded(city)) {
    const resources = buildEndedResources({
      t,
      city,
      participated: endedAccess.state === "allowed",
      canShareReferrals,
    })
    resources[0].path = overviewPath
    if (hasCustomHome) resources.unshift(homeResource)
    return { resources, doorName: null, permissionsLoading }
  }

  // Whether this person has anything to see in the calendar. Hides the entire
  // events module when not.
  // Whether humans can *create* events is a separate setting handled
  // inside the events page itself (event_settings.event_enabled).
  const eventsEnabled = city?.events_enabled ?? true
  const attendeeDirectoryEnabled =
    !nobodyApplies && (city?.show_attendee_directory ?? false)

  const isCompanion = participation?.type === "companion"
  const acceptedApplications = getApplicationsForPopup().filter(
    (item) => item.status === "accepted",
  )
  const popupParticipationAccepted = hasAcceptedPopupParticipation(
    acceptedApplications,
    participation,
  )
  const hasPopupAccess =
    popupParticipationAccepted || popupAccess.state === "allowed"
  // Participants, plus whoever a restricted calendar lets in on its own terms:
  // signed-in users, or the hosts and named guests of one of its events.
  const eventsVisible =
    eventsEnabled && (hasPopupAccess || isCalendarGranted(city))
  const approvedApplicationFlowIds = new Set<string>(
    acceptedApplications.flatMap((item) =>
      item.sales_flow_id ? [item.sales_flow_id] : [],
    ),
  )
  const eligibleFlows = getEligiblePortalFlows({
    application: applicationFlows,
    direct: directFlows,
    upsale: upsaleFlows,
    approvedApplicationFlowIds,
    primaryFlowSlug: hasTicketAccess ? primaryFlowSlug : null,
  })
  const flowResources: Resource[] = eligibleFlows.map((flow) => ({
    name: flow.name,
    icon: ShoppingBag,
    status: "active",
    path: `/portal/${city.slug}/shop/${flow.slug}`,
    group: "checkouts",
    salesFlowId: flow.id,
  }))

  // Where nobody applies there is no application and no reviewer-controlled
  // attendee list, just an event overview that links to checkout plus a
  // passes view for managing existing purchases. The events module
  // (and its API Keys/Docs subsections) is not exposed in this flow.
  if (nobodyApplies && user) {
    const resources: Resource[] = [
      ...(hasCustomHome ? [homeResource] : []),
      {
        name: t("sidebar.passes"),
        icon: Ticket,
        status: "active",
        path: `/portal/${city.slug}/passes`,
        group: "commerce",
      },
      {
        name: t("sidebar.overview", { defaultValue: "Overview" }),
        icon: FileText,
        status: "active",
        path: `${overviewPath}${flowQuery}`,
        group: "commerce",
      },
      {
        name: t("sidebar.orders"),
        icon: ReceiptText,
        status: "active",
        path: `/portal/${city.slug}/orders`,
        group: "commerce",
      },
      ...flowResources,
      ...(eventsVisible
        ? [
            {
              name: t("sidebar.events"),
              icon: CalendarDays,
              status: "active" as const,
              path: `/portal/${city.slug}/events`,
              group: "community" as const,
              children: [
                {
                  name: t("sidebar.venues"),
                  icon: MapPin,
                  status: "active" as const,
                  path: `/portal/${city.slug}/events/venues`,
                },
              ],
            },
          ]
        : []),
      // Nobody applies, so there is no directory: only events can open it.
      buildAgenticAccessResource({
        t,
        visible: hasPopupAccess && eventsEnabled,
      }),
    ]

    return { resources, doorName: null, permissionsLoading }
  }

  if (isCompanion) {
    const resources: Resource[] = [
      ...(hasCustomHome ? [homeResource] : []),
      {
        name: t("sidebar.passes"),
        icon: Ticket,
        status: "active",
        path: `/portal/${city.slug}/passes`,
        group: "commerce",
      },
      {
        name: t("sidebar.companion"),
        icon: Users,
        status: "active",
        path: `${overviewPath}${flowQuery}`,
        group: "commerce",
        children: [
          {
            name: t("sidebar.status"),
            status: "inactive",
            value: "companion",
          },
        ],
      },
      {
        name: t("sidebar.orders"),
        icon: ReceiptText,
        status: "active",
        path: `/portal/${city?.slug}/orders`,
        group: "commerce",
      },
      ...flowResources,
      {
        name: t("sidebar.events"),
        icon: CalendarDays,
        status: eventsVisible ? "active" : "hidden",
        path: `/portal/${city?.slug}/events${flowQuery}`,
        group: "community",
        children: [
          {
            name: t("sidebar.venues"),
            icon: MapPin,
            status: eventsVisible ? "active" : "hidden",
            path: `/portal/${city?.slug}/events/venues${flowQuery}`,
          },
        ],
      },
      buildDirectoryResource({
        t,
        slug: city.slug,
        hasAcceptedParticipation: hasPopupAccess,
        attendeeDirectoryEnabled,
      }),
      buildAgenticAccessResource({
        t,
        visible: hasPopupAccess && (eventsEnabled || attendeeDirectoryEnabled),
      }),
    ]

    return { resources, doorName: null, permissionsLoading }
  }

  const resources: Resource[] = [
    ...(hasCustomHome ? [homeResource] : []),
    {
      name: t("sidebar.application"),
      icon: FileText,
      status: "active",
      path: `${overviewPath}${flowQuery}`,
      group: "commerce",
    },
    {
      name: t("sidebar.passes"),
      icon: Ticket,
      status:
        popupParticipationAccepted || popupAccess.state === "allowed"
          ? "active"
          : "hidden",
      path: `/portal/${city.slug}/passes`,
      group: "commerce",
    },
    {
      name: t("sidebar.orders"),
      icon: ReceiptText,
      status: "active",
      path: `/portal/${city?.slug}/orders`,
      group: "commerce",
    },
    ...flowResources,
    buildDirectoryResource({
      t,
      slug: city?.slug,
      hasAcceptedParticipation: hasPopupAccess,
      attendeeDirectoryEnabled,
    }),
    {
      name: t("sidebar.events"),
      icon: CalendarDays,
      status: eventsVisible ? "active" : "hidden",
      path: `/portal/${city?.slug}/events${flowQuery}`,
      group: "community",
      children: [
        {
          name: t("sidebar.venues"),
          icon: MapPin,
          status: eventsVisible ? "active" : "hidden",
          path: `/portal/${city?.slug}/events/venues${flowQuery}`,
        },
      ],
    },
    buildAgenticAccessResource({
      t,
      visible: hasPopupAccess && (eventsEnabled || attendeeDirectoryEnabled),
    }),
    {
      name: t("sidebar.referrals"),
      icon: Link2,
      // The backend decides, from the flow the attendee came through: the
      // popup's own referrals_enabled no longer follows that switch.
      status: canShareReferrals ? "active" : "hidden",
      path: `/portal/${city?.slug}/referrals${flowQuery}`,
      group: "community",
    },
  ]

  return { resources, doorName, permissionsLoading }
}
export default useResources
