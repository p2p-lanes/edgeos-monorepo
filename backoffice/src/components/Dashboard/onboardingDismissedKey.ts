/**
 * localStorage key marking the onboarding as skipped for this browser.
 * Per-tenant so a superadmin hopping between workspaces doesn't dismiss it
 * globally. Shared by the `/` redirect and the `/onboarding` route. Kept out
 * of TrialOnboarding.tsx so the dashboard does not download that screen.
 */
export const onboardingDismissedKey = (tenantId: string) =>
  `trial_onboarding_dismissed_${tenantId}`
