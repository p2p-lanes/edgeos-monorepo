import { useForm } from "@tanstack/react-form"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { Hash, ListOrdered, ShieldCheck, Tag, Workflow } from "lucide-react"
import { useRef, useState } from "react"

import {
  type ApiError,
  type PopupAdmin,
  PopupsService,
  type SalesFlowCreate,
  type SalesFlowPublic,
  SalesFlowsService,
  type SalesFlowUpdate,
} from "@/client"
import { AttendeeCategoriesEditor } from "@/components/attendee-categories/AttendeeCategoriesEditor"
import { DangerZone } from "@/components/Common/DangerZone"
import { FieldError } from "@/components/Common/FieldError"
import {
  type ConfigFieldKind,
  ConfigFieldRow,
} from "@/components/forms/ConfigFieldRow"
import { ConfigSectionRow } from "@/components/forms/ConfigSectionRow"
import { RestrictionRuleEditor } from "@/components/forms/RestrictionRuleEditor"
import { ReviewersManager } from "@/components/forms/ReviewersManager"
import { SalesFlowVisibilityNote } from "@/components/forms/SalesFlowVisibilityNote"
import { SimpleFiAccountStatus } from "@/components/forms/SimpleFiAccountStatus"
import { Button } from "@/components/ui/button"
import {
  HeroInput,
  InlineRow,
  InlineSection,
} from "@/components/ui/inline-form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import {
  UnsavedChangesDialog,
  useUnsavedChanges,
} from "@/hooks/useUnsavedChanges"
import { CONFIG_FIELDS, CONFIG_SECTIONS } from "@/lib/salesFlowConfigSections"
import {
  draftsToRestrictionRule,
  parseRestrictionRuleToDrafts,
} from "@/lib/salesFlowRestrictionRule"
import { summarizeSection } from "@/lib/salesFlowSectionSummary"
import { normalizeSimpleFiApiKey } from "@/lib/simplefi"
import { createErrorHandler } from "@/utils"

function rawToInput(
  kind: ConfigFieldKind,
  raw: string | number | boolean | null | undefined,
): string {
  if (raw === null || raw === undefined) {
    return kind === "boolean" ? "false" : ""
  }
  if (kind === "boolean") return String(Boolean(raw))
  return String(raw)
}

function parseDraftValue(
  kind: ConfigFieldKind,
  draft: string,
): string | number | boolean | null {
  if (kind === "boolean") return draft === "true"
  if (draft === "") return null
  if (kind === "number" || kind === "currency" || kind === "percentage")
    return Number(draft)
  return draft
}

function recommendedVisibilityForType(type: SalesFlowCreate["type"]) {
  return type === "direct" ? "direct_url_only" : "portal_listed"
}

/**
 * The flow's stored values. Blank pricing fields inherit live popup defaults;
 * other settings are owned by the flow.
 *
 * A secret starts empty no matter what is stored. Loading it would put the
 * value in the DOM for anyone who opens the page or its devtools, and an
 * operator never needs to read a secret back to replace it. Empty means
 * "leave it as it is" on save, which is what `configPayload` relies on.
 */
function buildInitialConfig(
  defaultValues?: SalesFlowPublic,
): Record<string, string> {
  return Object.fromEntries(
    CONFIG_FIELDS.map((field) => [
      field.key,
      field.kind === "secret"
        ? ""
        : rawToInput(
            field.kind,
            defaultValues?.[field.key as keyof SalesFlowPublic] as never,
          ),
    ]),
  )
}

interface SalesFlowFormProps {
  popupId: string
  defaultValues?: SalesFlowPublic
  onSuccess: () => void
}

/**
 * Pydantic model-level validators (assert_restriction_rule_allowed_for_type)
 * report `loc = ["body"]`, not a `restriction_rule`-scoped path, so the
 * only reliable signal is the message text itself — every restriction_rule
 * validation error, structural or type-guard, starts with that field name.
 */
function extractRestrictionRuleError(err: ApiError): string | undefined {
  const detail = (
    err.body as { detail?: string | Array<{ msg: string }> } | undefined
  )?.detail
  const messages = Array.isArray(detail)
    ? detail.map((d) => d.msg)
    : typeof detail === "string"
      ? [detail]
      : []
  return messages.find((msg) => msg.includes("restriction_rule"))
}

export function SalesFlowForm({
  popupId,
  defaultValues,
  onSuccess,
}: SalesFlowFormProps) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data: popup } = useQuery({
    queryKey: ["popups", popupId, "pricing"],
    queryFn: () => PopupsService.getPopup({ popupId }),
  })
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const { isOperatorOrAbove } = useAuth()
  const isEdit = !!defaultValues
  const readOnly = !isOperatorOrAbove
  const visibilityAutoManaged = useRef(!isEdit)

  // Everything starts closed. The answers are all on screen either way, and
  // opening one is a decision to change it rather than to read it.
  const [openSections, setOpenSections] = useState<string[]>([])

  const { data: settingsByType } = useQuery({
    queryKey: ["sales-flows", "settings-by-type"],
    queryFn: () => SalesFlowsService.listSettingsByType(),
    staleTime: Number.POSITIVE_INFINITY,
  })
  const [restrictionRuleError, setRestrictionRuleError] = useState<string>()

  const handleMutationError = (err: ApiError) => {
    setRestrictionRuleError(extractRestrictionRuleError(err))
    createErrorHandler(showErrorToast)(err)
  }

  const createMutation = useMutation({
    mutationFn: (data: SalesFlowCreate) =>
      SalesFlowsService.createSalesFlow({ requestBody: data }),
    onSuccess: (data) => {
      showSuccessToast("Sales flow created successfully", {
        label: "View",
        onClick: () =>
          navigate({ to: "/sales-flows/$id/edit", params: { id: data.id } }),
      })
      queryClient.invalidateQueries({ queryKey: ["sales-flows"] })
      form.reset()
      onSuccess()
    },
    onError: handleMutationError,
  })

  const updateMutation = useMutation({
    mutationFn: (data: SalesFlowUpdate) =>
      SalesFlowsService.updateSalesFlow({
        flowId: defaultValues!.id,
        requestBody: data,
      }),
    onSuccess: () => {
      showSuccessToast("Sales flow updated successfully")
      queryClient.invalidateQueries({ queryKey: ["sales-flows"] })
      form.reset()
      onSuccess()
    },
    onError: handleMutationError,
  })

  const deleteMutation = useMutation({
    mutationFn: () =>
      SalesFlowsService.deleteSalesFlow({ flowId: defaultValues!.id }),
    onSuccess: () => {
      showSuccessToast("Sales flow deleted successfully")
      queryClient.invalidateQueries({ queryKey: ["sales-flows"] })
      navigate({ to: "/sales-flows" })
    },
    onError: createErrorHandler(showErrorToast),
  })

  const form = useForm({
    defaultValues: {
      slug: defaultValues?.slug ?? "",
      name: defaultValues?.name ?? "",
      type: defaultValues?.type ?? "application",
      visibility: defaultValues?.visibility ?? "portal_listed",
      is_default: defaultValues?.is_default ?? false,
      order: defaultValues?.order?.toString() ?? "0",
      identity_mode: defaultValues?.identity_mode ?? "portal_auth",
      config: buildInitialConfig(defaultValues),
      restrictionRule: parseRestrictionRuleToDrafts(
        defaultValues?.restriction_rule ?? null,
      ),
    },
    onSubmit: ({ value }) => {
      if (readOnly) return
      setRestrictionRuleError(undefined)
      const configPayload = Object.fromEntries(
        CONFIG_FIELDS.filter(
          // An untouched secret field is empty, and empty must not clear a
          // stored secret — omitting the key leaves it as it is.
          (field) => field.kind !== "secret" || value.config[field.key] !== "",
        ).map((field) => [
          field.key,
          parseDraftValue(
            field.kind,
            field.key === "simplefi_api_key"
              ? normalizeSimpleFiApiKey(value.config[field.key])
              : value.config[field.key],
          ),
        ]),
      )
      const basePayload = {
        slug: value.slug,
        type: value.type,
        visibility: value.visibility,
        is_default: value.is_default,
        order: Number(value.order),
        identity_mode: value.identity_mode,
        restriction_rule: value.restrictionRule.unsupported
          ? defaultValues?.restriction_rule
          : draftsToRestrictionRule(
              value.restrictionRule.combinator,
              value.restrictionRule.leaves,
            ),
        ...configPayload,
      }
      if (isEdit) {
        updateMutation.mutate(basePayload)
      } else {
        if (!value.slug || !value.name) {
          showErrorToast("Please fill in slug and name")
          return
        }
        createMutation.mutate({
          popup_id: popupId,
          name: value.name,
          ...basePayload,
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
          if (!readOnly) form.handleSubmit()
        }}
        className="mx-auto max-w-2xl space-y-6"
      >
        {!isEdit && (
          <div className="space-y-3">
            <form.Field
              name="name"
              validators={{
                onBlur: ({ value }) =>
                  !readOnly && !value ? "Name is required" : undefined,
              }}
            >
              {(field) => (
                <div>
                  <HeroInput
                    placeholder="FLOW NAME"
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    disabled={readOnly}
                  />
                  <FieldError errors={field.state.meta.errors} />
                </div>
              )}
            </form.Field>
          </div>
        )}

        {!isEdit && <Separator />}

        <InlineSection title="Identity">
          <form.Field
            name="slug"
            validators={{
              onBlur: ({ value }) =>
                !readOnly && !value ? "Slug is required" : undefined,
            }}
          >
            {(field) => (
              <div>
                <InlineRow
                  icon={<Tag className="h-4 w-4 text-muted-foreground" />}
                  label="Slug"
                  description="Used in the checkout URL for this flow"
                >
                  <Input
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(e) => field.handleChange(e.target.value)}
                    disabled={readOnly}
                    className="w-48 text-sm"
                  />
                </InlineRow>
                <FieldError errors={field.state.meta.errors} />
              </div>
            )}
          </form.Field>

          <form.Field name="type">
            {(field) => (
              <InlineRow
                icon={<Workflow className="h-4 w-4 text-muted-foreground" />}
                label="Type"
              >
                <Select
                  value={field.state.value}
                  onValueChange={(value) => {
                    field.handleChange(value as typeof field.state.value)
                    if (visibilityAutoManaged.current) {
                      form.setFieldValue(
                        "visibility",
                        recommendedVisibilityForType(
                          value as SalesFlowCreate["type"],
                        ),
                      )
                    }
                  }}
                  disabled={readOnly}
                >
                  <SelectTrigger
                    aria-label="Flow type"
                    className="w-40 text-sm"
                    size="sm"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="application">Application</SelectItem>
                    <SelectItem value="direct">Direct</SelectItem>
                    <SelectItem value="upsale">Upsale</SelectItem>
                  </SelectContent>
                </Select>
              </InlineRow>
            )}
          </form.Field>

          <form.Field name="visibility">
            {(field) => (
              <InlineRow
                icon={<ListOrdered className="h-4 w-4 text-muted-foreground" />}
                label="Visibility"
                description="Direct-URL-only flows are hidden from the portal listing but still reachable by URL"
              >
                <Select
                  value={field.state.value}
                  onValueChange={(value) => {
                    visibilityAutoManaged.current = false
                    field.handleChange(value as typeof field.state.value)
                  }}
                  disabled={readOnly}
                >
                  <SelectTrigger
                    aria-label="Flow visibility"
                    className="w-48 text-sm"
                    size="sm"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="portal_listed">Portal Listed</SelectItem>
                    <SelectItem value="direct_url_only">
                      Direct URL Only
                    </SelectItem>
                  </SelectContent>
                </Select>
              </InlineRow>
            )}
          </form.Field>

          <form.Subscribe selector={(state) => state.values.type}>
            {(type) => <SalesFlowVisibilityNote type={type} />}
          </form.Subscribe>

          <form.Field name="order">
            {(field) => (
              <InlineRow
                icon={<Hash className="h-4 w-4 text-muted-foreground" />}
                label="Order"
                description="Lower numbers appear first in the portal listing"
              >
                <Input
                  type="number"
                  value={field.state.value}
                  onChange={(e) => field.handleChange(e.target.value)}
                  disabled={readOnly}
                  className="w-24 text-sm"
                />
              </InlineRow>
            )}
          </form.Field>

          <form.Field name="is_default">
            {(field) => (
              <InlineRow
                icon={<ShieldCheck className="h-4 w-4 text-muted-foreground" />}
                label="Primary Flow"
                description="Identifies the primary flow for this event"
              >
                <Switch
                  checked={field.state.value}
                  onCheckedChange={(val) => field.handleChange(val)}
                  disabled={readOnly}
                />
              </InlineRow>
            )}
          </form.Field>
        </InlineSection>

        <form.Subscribe selector={(state) => state.values.type}>
          {(flowType) =>
            flowType === "application" ? (
              <>
                <Separator />
                {defaultValues ? (
                  <ReviewersManager
                    popupId={popupId}
                    tenantId={defaultValues.tenant_id}
                    flowId={defaultValues.id}
                    reviewersMode={defaultValues.reviewers_mode}
                    readOnly={readOnly}
                    variant="inline"
                  />
                ) : (
                  <InlineSection title="Reviewers">
                    <p className="text-sm text-muted-foreground">
                      New sales flows inherit the event's reviewers. You can
                      assign reviewers specific to this flow after creating it.
                    </p>
                  </InlineSection>
                )}

                {isEdit && defaultValues && (
                  <>
                    <Separator />
                    <AttendeeCategoriesEditor
                      popupId={popupId}
                      flowId={defaultValues.id}
                      readOnly={readOnly}
                    />
                  </>
                )}
              </>
            ) : null
          }
        </form.Subscribe>

        <Separator />

        <InlineSection title="Restriction Rule">
          <p className="px-1 text-xs text-muted-foreground">
            Gate purchases from this flow behind buyer conditions. No conditions
            means every eligible buyer can purchase.
          </p>
          <form.Field name="restrictionRule">
            {(field) => (
              <RestrictionRuleEditor
                popupId={popupId}
                combinator={field.state.value.combinator}
                leaves={field.state.value.leaves}
                unsupported={field.state.value.unsupported}
                onChange={(combinator, leaves) =>
                  field.handleChange({
                    combinator,
                    leaves,
                    unsupported: field.state.value.unsupported,
                  })
                }
                readOnly={readOnly}
                error={restrictionRuleError}
              />
            )}
          </form.Field>
        </InlineSection>

        {/*
          Sections follow the type chosen in this form, not the saved one, so
          picking "direct" hides the application settings straight away
          instead of after a save. A section whose every field is filtered
          out is not rendered — an empty heading reads as a missing feature.
        */}
        <form.Subscribe
          selector={(state) =>
            [state.values.type, state.values.config] as const
          }
        >
          {([flowType, config]) => (
            <div className="overflow-hidden rounded-xl border">
              {CONFIG_SECTIONS.map((section) => {
                // Which settings this kind of flow can use is the server's
                // answer, not a second opinion kept here. It already decides
                // what a new flow is seeded with and what a copy carries
                // across; a copy of it deciding what to render would drift,
                // and the screen would offer settings the server never keeps.
                const usable = settingsByType?.settings[flowType as string]
                const fields = section.fields.filter(
                  (f) => !usable || usable.includes(f.key),
                )
                if (fields.length === 0) return null

                // Summarized from the draft, not the saved row, so the answer
                // on the line follows an edit instead of waiting for a save.
                const parsed = Object.fromEntries(
                  section.fields.map((f) => {
                    const draft =
                      (config as Record<string, string>)[f.key] ?? ""
                    // A secret is never loaded into the form, so its draft is
                    // empty even when one is stored. Reading the draft would
                    // have the summary announce "unsigned" about a handover
                    // that is signed — confidently, and wrongly.
                    if (f.kind === "secret" && draft === "") {
                      return [
                        f.key,
                        defaultValues?.[f.key as keyof SalesFlowPublic]
                          ? "stored"
                          : null,
                      ]
                    }
                    return [f.key, parseDraftValue(f.kind, draft)]
                  }),
                )
                const { answer, active } = summarizeSection(
                  section.title,
                  parsed,
                )

                return (
                  <ConfigSectionRow
                    key={section.title}
                    title={section.title}
                    description={section.description}
                    answer={answer}
                    active={active}
                    open={openSections.includes(section.title)}
                    onToggle={() =>
                      setOpenSections((current) =>
                        current.includes(section.title)
                          ? current.filter((t) => t !== section.title)
                          : [...current, section.title],
                      )
                    }
                  >
                    {fields.map((fieldConfig) => (
                      <form.Field
                        key={fieldConfig.key}
                        name={`config.${fieldConfig.key}` as "config"}
                      >
                        {(field) => (
                          <ConfigFieldRow
                            fieldKey={fieldConfig.key}
                            label={fieldConfig.label}
                            description={fieldConfig.description}
                            inheritedValue={
                              fieldConfig.kind === "percentage"
                                ? String(
                                    popup?.[
                                      fieldConfig.key as keyof PopupAdmin
                                    ] ?? 0,
                                  )
                                : undefined
                            }
                            kind={fieldConfig.kind}
                            options={fieldConfig.options}
                            value={field.state.value as unknown as string}
                            onValueChange={(value) =>
                              field.handleChange(value as never)
                            }
                            readOnly={readOnly}
                            isConfigured={Boolean(
                              defaultValues?.[
                                fieldConfig.key as keyof SalesFlowPublic
                              ],
                            )}
                            footer={
                              fieldConfig.key === "simplefi_api_key" ? (
                                <SimpleFiAccountStatus
                                  draftApiKey={
                                    field.state.value as unknown as string
                                  }
                                  saved={{
                                    merchantName:
                                      defaultValues?.simplefi_merchant_name,
                                    webhookPublicKey:
                                      defaultValues?.simplefi_webhook_public_key,
                                  }}
                                  className="w-80"
                                />
                              ) : undefined
                            }
                          />
                        )}
                      </form.Field>
                    ))}
                  </ConfigSectionRow>
                )
              })}
            </div>
          )}
        </form.Subscribe>

        <Separator />

        <div className="flex gap-4">
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate({ to: "/sales-flows" })}
          >
            {readOnly ? "Back" : "Cancel"}
          </Button>
          {!readOnly && (
            <LoadingButton type="submit" loading={isPending}>
              {isEdit ? "Save Changes" : "Create Sales Flow"}
            </LoadingButton>
          )}
        </div>
      </form>

      {isEdit && !readOnly && (
        <div className="mx-auto max-w-2xl">
          <DangerZone
            description="Once you delete this unused sales flow, it and its configuration will be permanently removed."
            onDelete={() => deleteMutation.mutate()}
            isDeleting={deleteMutation.isPending}
            confirmText="Delete Sales Flow"
            resourceName={defaultValues.name}
            variant="inline"
          />
        </div>
      )}
      <UnsavedChangesDialog blocker={blocker} />
    </div>
  )
}
