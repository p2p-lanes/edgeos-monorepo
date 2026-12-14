import { useForm } from "@tanstack/react-form"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import {
  Check,
  Copy,
  Globe,
  HelpCircle,
  Image,
  Info,
  Lock,
  Mail,
  Megaphone,
  ShoppingCart,
  User,
} from "lucide-react"
import { useState } from "react"
import {
  PopupsService,
  type TenantCreate,
  type TenantPublic,
  TenantsService,
  type TenantUpdate,
} from "@/client"
import { DangerZone } from "@/components/Common/DangerZone"
import { FieldError } from "@/components/Common/FieldError"
import { PublishableKeysSection } from "@/components/forms/PublishableKeysSection"
import { TenantCredentialsSection } from "@/components/forms/TenantCredentialsSection"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ImageUpload } from "@/components/ui/image-upload"
import {
  HeroInput,
  InlineRow,
  InlineSection,
} from "@/components/ui/inline-form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import {
  UnsavedChangesDialog,
  useUnsavedChanges,
} from "@/hooks/useUnsavedChanges"
import { createErrorHandler } from "@/utils"

/** Reject hostnames that contain a scheme, path, or port — mirrors backend validator. */
function validateHostname(
  value: string,
  example = "checkout.example.com",
): string | undefined {
  if (!value) return undefined
  if (value.includes("://") || value.includes("/") || value.includes(":")) {
    return `Enter a plain hostname (no scheme, path, or port). Example: ${example}`
  }
  return undefined
}

interface TenantFormProps {
  defaultValues?: TenantPublic
  onSuccess: () => void
}

const PORTAL_DOMAIN = import.meta.env.VITE_PORTAL_DOMAIN ?? ""

export function TenantForm({ defaultValues, onSuccess }: TenantFormProps) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { user, isSuperadmin, isAdmin } = useAuth()
  const [copied, setCopied] = useState(false)

  const cnameTarget =
    defaultValues?.slug && PORTAL_DOMAIN
      ? `${defaultValues.slug}.${PORTAL_DOMAIN}`
      : null

  function copyToClipboard() {
    if (!cnameTarget) return
    navigator.clipboard.writeText(cnameTarget)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const isEdit = !!defaultValues

  // Query active popups for the landing_mode warning (OI-3, ADR-8)
  const { data: popupsData } = useQuery({
    queryKey: ["popups", { tenantId: defaultValues?.id, status: "active" }],
    queryFn: () => PopupsService.listPopups({ limit: 100 }),
    enabled: isEdit && isSuperadmin,
  })
  const activePopupCount = (popupsData?.results ?? []).filter(
    // A gathering past its last day is ended even while stored as active.
    (p) => (p.effective_status ?? p.status) === "active",
  ).length

  const createMutation = useMutation({
    mutationFn: (data: TenantCreate) =>
      TenantsService.createTenant({ requestBody: data }),
    onSuccess: () => {
      showSuccessToast("Organization created successfully")
      queryClient.invalidateQueries({ queryKey: ["tenants"] })
      form.reset()
      onSuccess()
    },
    onError: createErrorHandler(showErrorToast),
  })

  const updateMutation = useMutation({
    mutationFn: (data: TenantUpdate) =>
      TenantsService.updateTenant({
        tenantId: defaultValues!.id,
        requestBody: data,
      }),
    onSuccess: () => {
      showSuccessToast("Organization updated successfully")
      queryClient.invalidateQueries({ queryKey: ["tenants"] })
      form.reset()
      onSuccess()
    },
    onError: createErrorHandler(showErrorToast),
  })

  const toggleActivationMutation = useMutation({
    mutationFn: (active: boolean) =>
      TenantsService.updateTenant({
        tenantId: defaultValues!.id,
        requestBody: { custom_domain_active: active },
      }),
    onSuccess: (_, active) => {
      showSuccessToast(active ? "Domain activated" : "Domain deactivated")
      queryClient.invalidateQueries({ queryKey: ["tenants"] })
    },
    onError: createErrorHandler(showErrorToast),
  })

  const deleteMutation = useMutation({
    mutationFn: () =>
      TenantsService.deleteTenant({ tenantId: defaultValues!.id }),
    onSuccess: () => {
      showSuccessToast("Organization deleted successfully")
      queryClient.invalidateQueries({ queryKey: ["tenants"] })
      navigate({ to: "/organizations" })
    },
    onError: createErrorHandler(showErrorToast),
  })

  const smtpTestMutation = useMutation({
    mutationFn: () =>
      TenantsService.sendSmtpTestEmail({
        tenantId: defaultValues!.id,
        requestBody: { to_email: user?.email ?? undefined },
      }),
    onSuccess: (response) => {
      showSuccessToast(response.message)
    },
    onError: createErrorHandler(showErrorToast),
  })

  const form = useForm({
    defaultValues: {
      name: defaultValues?.name ?? "",
      sender_email: defaultValues?.sender_email ?? "",
      sender_name: defaultValues?.sender_name ?? "",
      image_url: defaultValues?.image_url ?? "",
      icon_url: defaultValues?.icon_url ?? "",
      logo_url: defaultValues?.logo_url ?? "",
      custom_domain: defaultValues?.custom_domain ?? "",
      landing_mode: (defaultValues?.landing_mode ?? "portal") as
        | "portal"
        | "checkout",
      meta_tracking_enabled: defaultValues?.meta_tracking_enabled ?? false,
      meta_pixel_id: defaultValues?.meta_pixel_id ?? "",
      meta_capi_access_token: "",
      ga_tracking_enabled: defaultValues?.ga_tracking_enabled ?? false,
      ga_measurement_id: defaultValues?.ga_measurement_id ?? "",
      ga_mp_api_secret: "",
      help_enabled: defaultValues?.help_enabled ?? false,
      help_email: defaultValues?.help_email ?? "",
      smtp_host: defaultValues?.smtp_host ?? "",
      smtp_port: defaultValues?.smtp_port ?? 587,
      smtp_user: defaultValues?.smtp_user ?? "",
      smtp_password: "",
      smtp_tls: defaultValues?.smtp_tls ?? true,
      smtp_ssl: defaultValues?.smtp_ssl ?? false,
    },
    onSubmit: ({ value }) => {
      const smtpHost = value.smtp_host.trim()
      const smtpUser = smtpHost ? value.smtp_user.trim() : ""

      if (isEdit) {
        const updateData: TenantUpdate = {
          name: value.name || null,
          sender_email: value.sender_email || null,
          sender_name: value.sender_name || null,
          image_url: value.image_url || null,
          icon_url: value.icon_url || null,
          logo_url: value.logo_url || null,
          // Map empty string to null for domain; never send custom_domain_active
          custom_domain: value.custom_domain || null,
          meta_tracking_enabled: value.meta_tracking_enabled,
          meta_pixel_id: value.meta_pixel_id || null,
          ga_tracking_enabled: value.ga_tracking_enabled,
          ga_measurement_id: value.ga_measurement_id || null,
          help_enabled: value.help_enabled,
          help_email: value.help_email || null,
          smtp_host: smtpHost || null,
          smtp_port: value.smtp_port || null,
          smtp_user: smtpUser || null,
          smtp_tls: value.smtp_tls,
          smtp_ssl: value.smtp_ssl,
        }
        // landing_mode is a SUPERADMIN-only field; the backend rejects any
        // non-null value sent by an ADMIN. Only include it for superadmins.
        if (isSuperadmin) {
          updateData.landing_mode = value.landing_mode
        }
        if (value.meta_capi_access_token) {
          updateData.meta_capi_access_token = value.meta_capi_access_token
        }
        if (value.ga_mp_api_secret) {
          updateData.ga_mp_api_secret = value.ga_mp_api_secret
        }
        if (smtpHost && value.smtp_password) {
          updateData.smtp_password = value.smtp_password
        } else if (!smtpUser && defaultValues?.smtp_password_configured) {
          updateData.smtp_password = null
        }
        updateMutation.mutate({
          ...updateData,
        })
      } else {
        createMutation.mutate({
          name: value.name,
          sender_email: value.sender_email || undefined,
          sender_name: value.sender_name || undefined,
          image_url: value.image_url || undefined,
          icon_url: value.icon_url || undefined,
          logo_url: value.logo_url || undefined,
          meta_tracking_enabled: value.meta_tracking_enabled,
          meta_pixel_id: value.meta_pixel_id || undefined,
          ga_tracking_enabled: value.ga_tracking_enabled,
          ga_measurement_id: value.ga_measurement_id || undefined,
          help_enabled: value.help_enabled,
          help_email: value.help_email || undefined,
          smtp_host: smtpHost || undefined,
          smtp_port: value.smtp_port || undefined,
          smtp_user: smtpUser || undefined,
          smtp_password: smtpHost
            ? value.smtp_password || undefined
            : undefined,
          smtp_tls: value.smtp_tls,
          smtp_ssl: value.smtp_ssl,
        })
      }
    },
  })

  const blocker = useUnsavedChanges(form)
  const isPending = createMutation.isPending || updateMutation.isPending

  return (
    <div className="space-y-6">
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          form.handleSubmit()
        }}
        className="mx-auto max-w-2xl space-y-6"
      >
        {/* Hero: Name */}
        <div className="space-y-3">
          <form.Field
            name="name"
            validators={{
              onBlur: ({ value }) => (!value ? "Name is required" : undefined),
            }}
          >
            {(field) => (
              <div>
                <HeroInput
                  placeholder="Organization Name"
                  value={field.state.value}
                  onBlur={field.handleBlur}
                  onChange={(e) => field.handleChange(e.target.value)}
                />
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>
        </div>

        <Separator />

        {/* Branding */}
        <InlineSection title="Branding">
          <form.Field name="image_url">
            {(field) => (
              <div className="space-y-2 py-3">
                <div className="flex items-center gap-3">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted">
                    <Image className="h-4 w-4 text-muted-foreground" />
                  </div>
                  <div>
                    <p className="text-sm font-medium">Background Image</p>
                    <p className="text-xs text-muted-foreground">
                      Full-screen background for the portal login page
                    </p>
                  </div>
                </div>
                <ImageUpload
                  value={field.state.value || null}
                  onChange={(url) => field.handleChange(url ?? "")}
                />
              </div>
            )}
          </form.Field>

          <form.Field name="logo_url">
            {(field) => (
              <div className="space-y-2 py-3">
                <div className="flex items-center gap-3">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted">
                    <Image className="h-4 w-4 text-muted-foreground" />
                  </div>
                  <div>
                    <p className="text-sm font-medium">Logo</p>
                    <p className="text-xs text-muted-foreground">
                      Main brand logo shown in the backoffice sidebar and the
                      portal login page
                    </p>
                  </div>
                </div>
                <ImageUpload
                  value={field.state.value || null}
                  onChange={(url) => field.handleChange(url ?? "")}
                />
              </div>
            )}
          </form.Field>

          <form.Field name="icon_url">
            {(field) => (
              <div className="space-y-2 py-3">
                <div className="flex items-center gap-3">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted">
                    <Image className="h-4 w-4 text-muted-foreground" />
                  </div>
                  <div>
                    <p className="text-sm font-medium">Icon</p>
                    <p className="text-xs text-muted-foreground">
                      Small icon used as the browser favicon and on the portal
                      login page
                    </p>
                  </div>
                </div>
                <ImageUpload
                  value={field.state.value || null}
                  onChange={(url) => field.handleChange(url ?? "")}
                />
              </div>
            )}
          </form.Field>
        </InlineSection>

        <Separator />

        {/* Marketing Tracking */}
        <InlineSection title="Marketing Tracking">
          <form.Field name="meta_tracking_enabled">
            {(field) => (
              <InlineRow
                icon={<Megaphone className="h-4 w-4 text-muted-foreground" />}
                label="Meta Pixel"
                description="Load the organization's Meta Pixel on the portal and checkout."
              >
                <Switch
                  id="meta_tracking_enabled"
                  aria-label="Meta Pixel"
                  checked={field.state.value}
                  onCheckedChange={field.handleChange}
                />
              </InlineRow>
            )}
          </form.Field>

          <form.Field
            name="meta_pixel_id"
            validators={{
              onBlur: ({ value, fieldApi }) => {
                const enabled = fieldApi.form.getFieldValue(
                  "meta_tracking_enabled",
                )
                if (enabled && !value)
                  return "Pixel ID is required when tracking is enabled"
                if (value && !/^\d+$/.test(value))
                  return "Pixel ID must contain only numbers"
                return undefined
              },
            }}
          >
            {(field) => (
              <div>
                <InlineRow
                  icon={<Megaphone className="h-4 w-4 text-muted-foreground" />}
                  label="Meta Pixel ID"
                  description="Shared by all gatherings in this organization."
                >
                  <Input
                    placeholder="123456789012345"
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    className="max-w-xs text-sm"
                    inputMode="numeric"
                  />
                </InlineRow>
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>

          {isEdit && (
            <form.Field name="meta_capi_access_token">
              {(field) => (
                <InlineRow
                  icon={<Lock className="h-4 w-4 text-muted-foreground" />}
                  label="CAPI Access Token"
                  description={
                    defaultValues?.meta_capi_configured
                      ? "A token is configured. Enter a new token only to replace it."
                      : "Optional server-side Conversions API token. Stored encrypted."
                  }
                >
                  <div className="flex items-center gap-2">
                    <Input
                      placeholder={
                        defaultValues?.meta_capi_configured
                          ? "Configured"
                          : "Paste access token"
                      }
                      type="password"
                      value={field.state.value}
                      onBlur={field.handleBlur}
                      onChange={(e) => field.handleChange(e.target.value)}
                      className="max-w-xs text-sm"
                    />
                    {defaultValues?.meta_capi_configured && (
                      <Badge variant="outline">Configured</Badge>
                    )}
                  </div>
                </InlineRow>
              )}
            </form.Field>
          )}

          <form.Field name="ga_tracking_enabled">
            {(field) => (
              <InlineRow
                icon={<Megaphone className="h-4 w-4 text-muted-foreground" />}
                label="Google Analytics"
                description="Load the organization's Google Analytics on the portal and checkout."
              >
                <Switch
                  id="ga_tracking_enabled"
                  aria-label="Google Analytics"
                  checked={field.state.value}
                  onCheckedChange={field.handleChange}
                />
              </InlineRow>
            )}
          </form.Field>

          <form.Field
            name="ga_measurement_id"
            validators={{
              onBlur: ({ value, fieldApi }) => {
                const enabled = fieldApi.form.getFieldValue(
                  "ga_tracking_enabled",
                )
                if (enabled && !value)
                  return "Measurement ID is required when tracking is enabled"
                if (value && !/^G-[A-Z0-9]+$/i.test(value))
                  return "Enter a valid Google Analytics measurement ID (e.g. G-XXXXXXXXXX)"
                return undefined
              },
            }}
          >
            {(field) => (
              <div>
                <InlineRow
                  icon={<Megaphone className="h-4 w-4 text-muted-foreground" />}
                  label="Measurement ID"
                  description="Shared by all gatherings in this organization."
                >
                  <Input
                    placeholder="G-XXXXXXXXXX"
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    className="max-w-xs text-sm"
                  />
                </InlineRow>
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>
          {isEdit && (
            <form.Field name="ga_mp_api_secret">
              {(field) => (
                <InlineRow
                  icon={<Lock className="h-4 w-4 text-muted-foreground" />}
                  label="Measurement Protocol API Secret"
                  description={
                    defaultValues?.ga_mp_configured
                      ? "A secret is configured. Enter a new secret only to replace it."
                      : "Optional server-side Google Analytics secret. Stored encrypted."
                  }
                >
                  <div className="flex items-center gap-2">
                    <Input
                      placeholder={
                        defaultValues?.ga_mp_configured
                          ? "Configured"
                          : "Paste API secret"
                      }
                      type="password"
                      value={field.state.value}
                      onBlur={field.handleBlur}
                      onChange={(e) => field.handleChange(e.target.value)}
                      className="max-w-xs text-sm"
                    />
                    {defaultValues?.ga_mp_configured && (
                      <Badge variant="outline">Configured</Badge>
                    )}
                  </div>
                </InlineRow>
              )}
            </form.Field>
          )}
        </InlineSection>

        <Separator />

        {/* Custom Domain */}
        {isEdit && (
          <InlineSection title="Custom Domain">
            {/* Domain input */}
            <form.Field
              name="custom_domain"
              validators={{
                onBlur: ({ value }) => validateHostname(value),
                onChange: ({ value }) => validateHostname(value),
              }}
            >
              {(field) => {
                const isActive = !!defaultValues?.custom_domain_active
                return (
                  <div>
                    <InlineRow
                      icon={
                        isActive ? (
                          <Lock className="h-4 w-4 text-muted-foreground" />
                        ) : (
                          <Globe className="h-4 w-4 text-muted-foreground" />
                        )
                      }
                      label="Custom Domain"
                      description={
                        isActive
                          ? "Deactivate the domain before making changes"
                          : "Hostname only — no scheme, path, or port"
                      }
                    >
                      <div className="flex items-center gap-2">
                        <Input
                          placeholder="checkout.example.com"
                          value={field.state.value}
                          onBlur={field.handleBlur}
                          onChange={(e) => field.handleChange(e.target.value)}
                          disabled={isActive}
                          className="max-w-xs text-sm"
                        />
                        {field.state.value && (
                          <Badge
                            className={
                              isActive
                                ? "bg-success-soft text-success border-success/25"
                                : "bg-warning-soft text-warning border-warning/25"
                            }
                            variant="outline"
                          >
                            {isActive ? "Active" : "Pending Activation"}
                          </Badge>
                        )}
                        {isSuperadmin && field.state.value && (
                          <LoadingButton
                            type="button"
                            variant={isActive ? "outline" : "default"}
                            size="sm"
                            loading={toggleActivationMutation.isPending}
                            onClick={() =>
                              toggleActivationMutation.mutate(!isActive)
                            }
                          >
                            {isActive ? "Deactivate" : "Activate"}
                          </LoadingButton>
                        )}
                      </div>
                    </InlineRow>
                    <FieldError errors={field.state.meta.errors} />
                  </div>
                )
              }}
            </form.Field>

            {/* Persistent SSL / DNS warning */}
            <Alert className="border-warning/25 bg-warning-soft text-warning mt-2">
              <Info className="h-4 w-4 text-warning" />
              <AlertDescription className="text-warning space-y-2">
                <p>
                  This domain requires SSL and DNS configuration before it
                  becomes active. Contact support to activate once DNS is
                  configured.
                </p>
                {cnameTarget && (
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-warning">CNAME target:</span>
                    <code className="rounded bg-warning/10 px-2 py-0.5 text-xs font-mono text-warning border border-warning/25">
                      {cnameTarget}
                    </code>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="h-6 w-6 text-warning/80 hover:text-warning hover:bg-warning/10"
                      onClick={copyToClipboard}
                    >
                      {copied ? (
                        <Check className="h-3 w-3" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                    </Button>
                  </div>
                )}
              </AlertDescription>
            </Alert>

            {/* Landing Mode toggle — SUPERADMIN only (ADR-4, ADR-8) */}
            {isSuperadmin && (
              <form.Field name="landing_mode">
                {(field) => {
                  const isDomainActive = !!defaultValues?.custom_domain_active
                  const isCheckout = field.state.value === "checkout"
                  const showMultiPopupWarning =
                    isCheckout && activePopupCount > 1

                  return (
                    <div>
                      <InlineRow
                        icon={
                          <ShoppingCart className="h-4 w-4 text-muted-foreground" />
                        }
                        label="Landing Mode"
                        description={
                          isDomainActive
                            ? "Switch to Direct Checkout to send visitors straight to the checkout flow."
                            : "Activate the custom domain first to enable direct-checkout mode."
                        }
                      >
                        <Switch
                          id="landing_mode"
                          aria-label="Landing Mode"
                          checked={isCheckout}
                          onCheckedChange={(val) =>
                            field.handleChange(val ? "checkout" : "portal")
                          }
                          disabled={!isDomainActive}
                        />
                      </InlineRow>

                      {showMultiPopupWarning && (
                        <Alert className="border-warning/25 bg-warning-soft text-warning mt-2">
                          <Info className="h-4 w-4 text-warning" />
                          <AlertDescription className="text-warning">
                            This tenant has more than one active gathering. Only
                            one will be used as the landing checkout — the one
                            with the earliest start date. Make sure the intended
                            gathering is a{" "}
                            <strong>direct-sale gathering</strong>.
                            Application-type gatherings are not eligible and
                            will show a Coming Soon page instead.
                          </AlertDescription>
                        </Alert>
                      )}
                    </div>
                  )
                }}
              </form.Field>
            )}
          </InlineSection>
        )}

        <Separator />

        {/* Email Settings */}
        <InlineSection title="Email Settings">
          <form.Field
            name="sender_email"
            validators={{
              onBlur: ({ value }) => {
                if (value && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
                  return "Invalid email address"
                }
                return undefined
              },
            }}
          >
            {(field) => (
              <div>
                <InlineRow
                  icon={<Mail className="h-4 w-4 text-muted-foreground" />}
                  label="Sender Email"
                  description="Email for notifications"
                >
                  <Input
                    placeholder="noreply@acme.com"
                    type="email"
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    className="max-w-xs text-sm"
                  />
                </InlineRow>
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>

          <form.Field name="sender_name">
            {(field) => (
              <InlineRow
                icon={<User className="h-4 w-4 text-muted-foreground" />}
                label="Sender Name"
                description="Display name for emails"
              >
                <Input
                  placeholder="Acme Events"
                  value={field.state.value}
                  onBlur={field.handleBlur}
                  onChange={(e) => field.handleChange(e.target.value)}
                  className="max-w-xs text-sm"
                />
              </InlineRow>
            )}
          </form.Field>

          <div className="py-3">
            <Alert>
              <AlertDescription>
                Leave SMTP host empty to use the platform default. If custom
                SMTP is configured and delivery fails, emails will not fall back
                to the default provider.
              </AlertDescription>
            </Alert>
          </div>

          <form.Field
            name="smtp_host"
            validators={{
              onBlur: ({ value }) =>
                validateHostname(value, "smtp.example.com"),
              onChange: ({ value }) =>
                validateHostname(value, "smtp.example.com"),
            }}
          >
            {(field) => (
              <div>
                <InlineRow
                  icon={<Mail className="h-4 w-4 text-muted-foreground" />}
                  label="SMTP Host"
                  description="SMTP server for this organization"
                >
                  <Input
                    placeholder="smtp.example.com"
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    className="max-w-xs text-sm"
                  />
                </InlineRow>
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>

          <form.Field
            name="smtp_port"
            validators={{
              onBlur: ({ value }) => {
                if (!value || value < 1 || value > 65535) {
                  return "Port must be between 1 and 65535"
                }
                return undefined
              },
            }}
          >
            {(field) => (
              <div>
                <InlineRow
                  icon={<Mail className="h-4 w-4 text-muted-foreground" />}
                  label="SMTP Port"
                  description="Common values are 587 for STARTTLS or 465 for SSL/TLS"
                >
                  <Input
                    type="number"
                    min={1}
                    max={65535}
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) =>
                      field.handleChange(Number(e.target.value) || 587)
                    }
                    className="max-w-xs text-sm"
                  />
                </InlineRow>
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>

          <form.Field name="smtp_user">
            {(field) => (
              <InlineRow
                icon={<User className="h-4 w-4 text-muted-foreground" />}
                label="SMTP Username"
                description="Leave blank for SMTP servers without auth"
              >
                <Input
                  placeholder="smtp-user@example.com"
                  value={field.state.value}
                  onBlur={field.handleBlur}
                  onChange={(e) => field.handleChange(e.target.value)}
                  className="max-w-xs text-sm"
                />
              </InlineRow>
            )}
          </form.Field>

          <form.Field name="smtp_password">
            {(field) => (
              <InlineRow
                icon={<Lock className="h-4 w-4 text-muted-foreground" />}
                label="SMTP Password"
                description={
                  defaultValues?.smtp_password_configured
                    ? "A password is configured. Enter a new value only to replace it."
                    : "Stored encrypted. Required when username is set."
                }
              >
                <div className="flex items-center gap-2">
                  <Input
                    placeholder={
                      defaultValues?.smtp_password_configured
                        ? "Configured"
                        : "SMTP password"
                    }
                    type="password"
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    className="max-w-xs text-sm"
                  />
                  {defaultValues?.smtp_password_configured && (
                    <Badge variant="outline">Configured</Badge>
                  )}
                </div>
              </InlineRow>
            )}
          </form.Field>

          <form.Field name="smtp_tls">
            {(field) => (
              <InlineRow
                icon={<Lock className="h-4 w-4 text-muted-foreground" />}
                label="STARTTLS"
                description="Upgrade the SMTP connection with STARTTLS"
              >
                <Switch
                  id="smtp_tls"
                  aria-label="STARTTLS"
                  checked={field.state.value}
                  onCheckedChange={(checked) => {
                    field.handleChange(checked)
                    if (checked) form.setFieldValue("smtp_ssl", false)
                  }}
                />
              </InlineRow>
            )}
          </form.Field>

          <form.Field name="smtp_ssl">
            {(field) => (
              <InlineRow
                icon={<Lock className="h-4 w-4 text-muted-foreground" />}
                label="SSL/TLS"
                description="Use implicit TLS from the start of the connection"
              >
                <Switch
                  id="smtp_ssl"
                  aria-label="SSL/TLS"
                  checked={field.state.value}
                  onCheckedChange={(checked) => {
                    field.handleChange(checked)
                    if (checked) form.setFieldValue("smtp_tls", false)
                  }}
                />
              </InlineRow>
            )}
          </form.Field>

          {isEdit && (
            <InlineRow
              icon={<Mail className="h-4 w-4 text-muted-foreground" />}
              label="Test Email"
              description={
                user?.email
                  ? `Send a test email to ${user.email}. Save changes before testing.`
                  : "Save changes before sending a test email."
              }
            >
              <LoadingButton
                type="button"
                variant="outline"
                loading={smtpTestMutation.isPending}
                disabled={!user?.email}
                onClick={() => smtpTestMutation.mutate()}
              >
                Send test email
              </LoadingButton>
            </InlineRow>
          )}
        </InlineSection>

        <Separator />

        {/* Portal Help Button */}
        <InlineSection title="Portal Help Button">
          <form.Field name="help_enabled">
            {(field) => (
              <InlineRow
                icon={<HelpCircle className="h-4 w-4 text-muted-foreground" />}
                label="Help Button"
                description="Show a floating help button on every portal page."
              >
                <Switch
                  id="help_enabled"
                  aria-label="Help Button"
                  checked={field.state.value}
                  onCheckedChange={field.handleChange}
                />
              </InlineRow>
            )}
          </form.Field>

          <form.Field
            name="help_email"
            validators={{
              onBlur: ({ value, fieldApi }) => {
                const enabled = fieldApi.form.getFieldValue("help_enabled")
                if (enabled && !value)
                  return "Help email is required when the help button is enabled"
                if (value && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
                  return "Invalid email address"
                }
                return undefined
              },
            }}
          >
            {(field) => (
              <div>
                <InlineRow
                  icon={
                    <HelpCircle className="h-4 w-4 text-muted-foreground" />
                  }
                  label="Help Email"
                  description="Where portal help requests are sent."
                >
                  <Input
                    placeholder="support@acme.com"
                    type="email"
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    className="max-w-xs text-sm"
                  />
                </InlineRow>
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>
        </InlineSection>

        <Separator />

        {/* Form Actions */}
        <div className="flex gap-4">
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate({ to: "/organizations" })}
          >
            Cancel
          </Button>
          <LoadingButton type="submit" loading={isPending}>
            {isEdit ? "Save Changes" : "Create Organization"}
          </LoadingButton>
        </div>
      </form>

      {isEdit && isAdmin && (
        <div className="mx-auto max-w-2xl">
          <PublishableKeysSection tenantId={defaultValues.id} />
        </div>
      )}

      {isEdit && isAdmin && (
        <div className="mx-auto max-w-2xl">
          <TenantCredentialsSection tenantId={defaultValues.id} />
        </div>
      )}

      {isEdit && (
        <div className="mx-auto max-w-2xl">
          <DangerZone
            description="Once you delete this organization, all associated data will be permanently removed. This action cannot be undone."
            onDelete={() => deleteMutation.mutate()}
            isDeleting={deleteMutation.isPending}
            confirmText="Delete Organization"
            resourceName={defaultValues.name}
            variant="inline"
          />
        </div>
      )}
      <UnsavedChangesDialog blocker={blocker} />
    </div>
  )
}
