export const queryKeys = {
  popups: {
    // Popups are translated server-side from Accept-Language, so the request
    // language is part of the identity: a list fetched in one language must
    // never answer for another.
    portal: (lang?: string | null) =>
      ["popups", "portal", { lang: lang ?? null }] as const,
    public: (lang?: string | null) =>
      ["popups", "public", { lang: lang ?? null }] as const,
  },
  applications: {
    mine: () => ["applications", "mine"] as const,
  },
  products: {
    byPopup: (popupId: string, salesFlowId?: string | null) =>
      ["products", popupId, salesFlowId ?? null] as const,
  },
  attendees: {
    directory: (popupId: string) =>
      ["attendees", "directory", popupId] as const,
    byHumanPopup: (popupId: string) => ["attendees", "human", popupId] as const,
  },
  purchases: {
    byPopup: (popupId: string) => ["purchases", popupId] as const,
  },
  cart: {
    byPopup: (popupId: string, salesFlowId?: string | null) =>
      ["cart", popupId, salesFlowId ?? null] as const,
  },
  participation: {
    byPopup: (popupId: string) => ["participation", popupId] as const,
  },
  payments: {
    all: ["payments"] as const,
    byApp: (applicationId: string) => ["payments", applicationId] as const,
    // Without a page: prefix of every page of the popup (for invalidation).
    // With one: the page is part of the identity, so a short page fetched
    // by one screen never stands in for a longer one another screen needs.
    byPopup: (popupId: string, page?: { skip: number; limit: number }) =>
      page
        ? (["payments", "popup", popupId, page] as const)
        : (["payments", "popup", popupId] as const),
  },
  humanPopupAccess: {
    byPopup: (popupId: string) => ["human-popup-access", popupId] as const,
  },
  groups: {
    mine: () => ["groups", "mine"] as const,
    // The private-event group picker: the same endpoint, a larger page.
    privateEventOptions: (popupId: string) =>
      ["my-groups-private", popupId] as const,
    detail: (groupId: string) => ["groups", "detail", groupId] as const,
    public: (slug: string) => ["groups", "public", slug] as const,
  },
  profile: {
    current: ["profile", "current"] as const,
    stats: ["profile", "stats"] as const,
    badges: ["profile", "badges"] as const,
    publicProfile: ["profile", "public-profile"] as const,
    // With an attendee, the list also flags what that person already holds.
    issuableBadges: (popupId: string, attendeeId?: string) =>
      attendeeId
        ? (["profile", "issuable-badges", popupId, attendeeId] as const)
        : (["profile", "issuable-badges", popupId] as const),
  },
  formSchema: {
    // `salesFlowId` (sdd/sales-flows D6 URL scheme, task 9.4) is part of the
    // identity — a named flow's schema must never be served from the
    // another flow's cache entry.
    // The schema is translated from Accept-Language, so the request language
    // is part of the identity too. Both are labeled keys of a trailing filter
    // object (as in `checkout.runtime`), so `portal(popupId)` alone still
    // matches every flow/language variant for invalidation.
    portal: (
      popupId: string,
      salesFlowId?: string | null,
      lang?: string | null,
    ) => {
      const filter: { salesFlowId?: string; lang?: string } = {}
      if (salesFlowId) filter.salesFlowId = salesFlowId
      if (lang) filter.lang = lang
      return ["form-schema", "portal", popupId, filter] as const
    },
  },
  checkout: {
    // The runtime payload is translated server-side from Accept-Language, so
    // the language is part of the cache identity. `flowSlug` (sdd/sales-flows
    // D6 URL scheme) is part of the identity too — a named flow's runtime
    // must never be served from another flow's cache entry, or vice
    // versa. Both dimensions are labeled keys of a trailing filter object
    // (not positional slots) so a flow slugged e.g. "es" can never collide
    // with the "es" language, and `runtime(slug)` alone still yields `{}` —
    // a filter that partially matches every flow/lang variant for broad
    // invalidation (see checkoutProvider.tsx).
    runtime: (slug: string, flowSlug?: string | null, lang?: string | null) => {
      const filter: { flowSlug?: string; lang?: string } = {}
      if (flowSlug) filter.flowSlug = flowSlug
      if (lang) filter.lang = lang
      return ["checkout", "runtime", slug, filter] as const
    },
    coupon: (slug: string, code: string) =>
      ["checkout", "coupon", slug, code] as const,
  },
  attendeeCategories: {
    byPopup: (popupId: string, salesFlowId?: string | null) =>
      ["attendee-categories", popupId, salesFlowId ?? null] as const,
  },
  salesFlows: {
    applicationEntry: (popupId: string, identifier: string | null) =>
      ["sales-flows", "application-entry", popupId, identifier] as const,
    portal: (popupId: string) => ["sales-flows", "portal", popupId] as const,
    portalDirect: (popupId: string) =>
      ["sales-flows", "portal", "direct", popupId] as const,
    portalUpsale: (popupId: string) =>
      ["sales-flows", "portal", "upsale", popupId] as const,
  },
} as const
