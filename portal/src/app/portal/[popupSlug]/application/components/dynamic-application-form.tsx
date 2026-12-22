"use client"

import { resolveFieldWidth } from "@edgeos/shared-form-ui"
import { AnimatePresence, motion } from "framer-motion"
import { ChevronLeft, ChevronRight } from "lucide-react"
import { memo, useCallback, useMemo, useState } from "react"
import { useTranslation } from "react-i18next"
import type { ApplicationPortalPublic, PopupPublic } from "@/client"
import { ButtonAnimated } from "@/components/ui/button"
import InputForm, { AddonInputForm } from "@/components/ui/Form/Input"
import SelectForm from "@/components/ui/Form/Select"
import { useApplication } from "@/providers/applicationProvider"
import type {
  ApplicationFormSchema,
  FormFieldSchema,
  FormSectionKind,
} from "@/types/form-schema"
import { getBoolean, getString } from "../hooks/form-values"
import { useApplicationForm } from "../hooks/use-application-form"
import { useSubmitApplication } from "../hooks/use-submit-application"
import { ApplicationFeeNotice } from "./application-fee-notice"
import { DynamicField } from "./fields/dynamic-field"
import { ProgressBar } from "./progress-bar"
import SectionWrapper from "./SectionWrapper"
import { ScholarshipSection } from "./scholarship-section"
import { SectionSeparator } from "./section-separator"

const animationProps = {
  initial: { opacity: 0, height: 0 },
  animate: { opacity: 1, height: "auto" },
  exit: { opacity: 0, height: 0 },
  transition: { duration: 0.3, ease: "easeInOut" },
}

function mapOptions(options?: string[]) {
  return (options ?? []).map((opt) => ({ value: opt, label: opt }))
}

interface BaseFieldProps {
  name: string
  field: FormFieldSchema
  value: unknown
  error?: string
  onChange: (name: string, value: unknown) => void
  displayGender: string
  handleGenderChange: (value: string) => void
  genderSpecifyValue: string
  genderSpecifyError?: string
}

const BaseField = memo(function BaseField({
  name,
  field,
  value,
  error,
  onChange,
  displayGender,
  handleGenderChange,
  genderSpecifyValue,
  genderSpecifyError,
}: BaseFieldProps) {
  const { t } = useTranslation()
  if (name === "telegram") {
    return (
      <AddonInputForm
        label={field.label}
        id="telegram"
        value={typeof value === "string" ? value : ""}
        onChange={(v) => onChange("telegram", v)}
        error={error}
        isRequired={field.required}
        subtitle={field.help_text}
        addon="@"
        placeholder={field.placeholder}
      />
    )
  }

  if (name === "gender") {
    return (
      <div className="flex flex-col gap-4 w-full">
        <SelectForm
          label={field.label}
          id="gender"
          value={displayGender}
          onChange={handleGenderChange}
          error={error}
          isRequired={field.required}
          options={mapOptions(field.options)}
        />
        <AnimatePresence>
          {displayGender === "Specify" && (
            <motion.div {...animationProps}>
              <InputForm
                isRequired
                label={t("form.gender_specify")}
                id="gender_specify"
                value={genderSpecifyValue}
                onChange={(v) => onChange("gender_specify", v)}
                error={genderSpecifyError}
              />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    )
  }

  const resolved = resolveFieldWidth(field)
  if (resolved === "half_row") {
    return (
      <div className="md:col-span-2 md:grid md:grid-cols-2 md:gap-4">
        <div>
          <DynamicField
            portalContentClassName="portal-chrome"
            name={name}
            field={field}
            value={value}
            error={error}
            onChange={onChange}
          />
        </div>
      </div>
    )
  }
  return (
    <div className={resolved === "full" ? "md:col-span-2" : ""}>
      <DynamicField
        portalContentClassName="portal-chrome"
        name={name}
        field={field}
        value={value}
        error={error}
        onChange={onChange}
      />
    </div>
  )
})

interface DynamicApplicationFormProps {
  schema: ApplicationFormSchema
  existingApplication?: ApplicationPortalPublic | null
  popup: PopupPublic
  /** Referral UUID carried from /r/{code} — attributed on application create (REQ-GR-009). */
  referralId?: string | null
  /**
   * Explicit target sales flow chosen from the gathering overview
   * (sdd/sales-flows D6 URL scheme, task 9.4). Omitted keeps the backend's
   * primary-flow resolution.
   */
  salesFlowId?: string | null
}

export function DynamicApplicationForm({
  schema,
  existingApplication,
  popup,
  referralId,
  salesFlowId,
}: DynamicApplicationFormProps) {
  const { t } = useTranslation()
  const { getRelevantApplication } = useApplication()
  // The application of the door this form is for. It already receives
  // `salesFlowId`, so asking without it would answer about another way
  // in (sdd/sales-flows-rediseno).
  const application = getRelevantApplication(salesFlowId)

  const { values, errors, handleChange, validate, progress } =
    useApplicationForm(schema, existingApplication, popup.id)

  const {
    handleSubmit,
    handleDraft,
    isDraftPending,
    isSubmitPending,
    isFeePaymentPending,
  } = useSubmitApplication({
    popup,
    schema,
    values,
    application,
    validate,
    referralId,
    salesFlowId,
  })

  const feeAlreadyPaid = Boolean(
    existingApplication &&
      popup.requires_application_fee &&
      existingApplication.status !== "draft" &&
      existingApplication.status !== "pending_fee",
  )
  const showFeeNotice = popup.requires_application_fee && !feeAlreadyPaid
  const formattedApplicationFee = useMemo(() => {
    const amount = Number(popup.application_fee_amount ?? 0)
    if (Number.isNaN(amount) || amount <= 0) {
      return null
    }

    return amount.toFixed(2)
  }, [popup.application_fee_amount])
  const submitLabel = showFeeNotice
    ? t("application.pay_and_submit", {
        amount: formattedApplicationFee
          ? `$${formattedApplicationFee}`
          : "$0.00",
      })
    : t("common.submit")

  const isMultiStep = popup.application_layout === "multi_step"
  const [currentStep, setCurrentStep] = useState(0)

  // Handle gender specify logic
  const handleGenderChange = useCallback(
    (value: string) => {
      handleChange("gender", value)
      if (value !== "Specify") {
        handleChange("gender_specify", "")
      }
    },
    [handleChange],
  )

  // Resolve display gender for select
  const displayGender = useMemo(() => {
    const g = getString(values, "gender")
    const genderField = schema.base_fields.gender
    if (g && genderField?.options && !genderField.options.includes(g))
      return "Specify"
    return g
  }, [values, schema.base_fields])

  // Single ordered list of sections: each block has base + custom fields, order follows schema.sections
  type SectionField = {
    name: string
    field: FormFieldSchema
    isCustom: boolean
  }
  type SectionBlock = {
    id: string
    title: string
    subtitle?: string
    kind: FormSectionKind
    fields: SectionField[]
  }

  const mergedSections = useMemo(() => {
    const bySectionId: Record<string, SectionField[]> = {}

    for (const [name, field] of Object.entries(schema.base_fields)) {
      const sectionId = field.section_id || "_unsectioned_base"
      if (!bySectionId[sectionId]) bySectionId[sectionId] = []
      bySectionId[sectionId].push({ name, field, isCustom: false })
    }
    for (const [name, field] of Object.entries(schema.custom_fields)) {
      const sectionId = field.section_id || "_unsectioned_custom"
      if (!bySectionId[sectionId]) bySectionId[sectionId] = []
      bySectionId[sectionId].push({
        name: `custom_${name}`,
        field,
        isCustom: true,
      })
    }

    for (const fields of Object.values(bySectionId)) {
      fields.sort((a, b) => (a.field.position ?? 0) - (b.field.position ?? 0))
    }

    const result: SectionBlock[] = []
    const sortedSections = [...(schema.sections ?? [])].sort(
      (a, b) => (a.order ?? 0) - (b.order ?? 0),
    )

    // 1. Unsectioned base first
    if (bySectionId._unsectioned_base?.length) {
      result.push({
        id: "_unsectioned_base",
        title: t("form.personal_info"),
        subtitle: t("form.personal_info_description"),
        kind: "standard",
        fields: bySectionId._unsectioned_base,
      })
      delete bySectionId._unsectioned_base
    }

    // 2. Schema sections in order (only include if has fields)
    for (const section of sortedSections) {
      const fields = bySectionId[section.id] ?? []
      if (fields.length === 0) continue
      result.push({
        id: section.id,
        title: section.label,
        subtitle: section.description ?? undefined,
        kind: section.kind,
        fields,
      })
      delete bySectionId[section.id]
    }

    // 3. Unsectioned custom
    if (bySectionId._unsectioned_custom?.length) {
      result.push({
        id: "_unsectioned_custom",
        title: t("form.additional_info"),
        kind: "standard",
        fields: bySectionId._unsectioned_custom,
      })
      delete bySectionId._unsectioned_custom
    }

    // 4. Remaining (section_id not in schema.sections)
    for (const [id, fields] of Object.entries(bySectionId)) {
      if (fields.length === 0) continue
      result.push({
        id,
        title: t("form.other"),
        kind: "standard",
        fields,
      })
    }

    return result
  }, [schema, t])

  const boundedStep = Math.min(
    currentStep,
    Math.max(mergedSections.length - 1, 0),
  )
  const visibleSections = isMultiStep
    ? mergedSections.slice(boundedStep, boundedStep + 1)
    : mergedSections
  const isLastStep = boundedStep >= mergedSections.length - 1
  const isFirstStep = boundedStep === 0

  return (
    <>
      {/* Below sm the form drops its card chrome so inputs use the full
          content width; nesting a padded card inside the page gutter left
          phones with squeezed fields. From sm up it is the usual card. */}
      <form
        noValidate
        onSubmit={handleSubmit}
        className="space-y-8 sm:rounded-2xl sm:border sm:border-border sm:bg-card sm:text-card-foreground sm:shadow-sm sm:p-6 md:p-10"
      >
        {isMultiStep && mergedSections.length > 1 && (
          <p className="text-sm text-heading-secondary text-center">
            {t("application.step_of", {
              current: boundedStep + 1,
              total: mergedSections.length,
            })}
          </p>
        )}

        {/* Sections in schema order (base + custom fields merged by position) */}
        {visibleSections.map(({ id, title, subtitle, kind, fields }) => {
          if (kind === "scholarship") {
            const scholarshipFields = Object.fromEntries(
              fields.filter((f) => !f.isCustom).map((f) => [f.name, f.field]),
            )
            return (
              <ScholarshipSection
                key={id}
                section={{ id, label: title, description: subtitle }}
                fields={scholarshipFields}
                scholarshipRequest={getBoolean(values, "scholarship_request")}
                scholarshipDetails={getString(values, "scholarship_details")}
                scholarshipVideoUrl={getString(values, "scholarship_video_url")}
                detailsError={errors.scholarship_details}
                videoUrlError={errors.scholarship_video_url}
                onScholarshipRequestChange={(checked) => {
                  handleChange("scholarship_request", checked)
                  if (!checked) {
                    handleChange("scholarship_details", "")
                    handleChange("scholarship_video_url", "")
                  }
                }}
                onDetailsChange={(value) =>
                  handleChange("scholarship_details", value)
                }
                onVideoUrlChange={(value) =>
                  handleChange("scholarship_video_url", value)
                }
              />
            )
          }
          return (
            <div key={id}>
              <SectionWrapper title={title} subtitle={subtitle}>
                <div className="grid gap-4 sm:grid-cols-2">
                  {fields.map(({ name, field, isCustom }) => {
                    if (!isCustom) {
                      return (
                        <BaseField
                          key={name}
                          name={name}
                          field={field}
                          value={values[name]}
                          error={errors[name]}
                          onChange={handleChange}
                          displayGender={displayGender}
                          handleGenderChange={handleGenderChange}
                          genderSpecifyValue={getString(
                            values,
                            "gender_specify",
                          )}
                          genderSpecifyError={errors.gender_specify}
                        />
                      )
                    }
                    const resolved = resolveFieldWidth(field)
                    if (resolved === "half_row") {
                      return (
                        <div
                          key={name}
                          className="md:col-span-2 md:grid md:grid-cols-2 md:gap-4"
                        >
                          <div>
                            <DynamicField
                              portalContentClassName="portal-chrome"
                              name={name}
                              field={field}
                              value={values[name]}
                              error={errors[name]}
                              onChange={handleChange}
                            />
                          </div>
                        </div>
                      )
                    }
                    return (
                      <div
                        key={name}
                        className={resolved === "full" ? "md:col-span-2" : ""}
                      >
                        <DynamicField
                          portalContentClassName="portal-chrome"
                          name={name}
                          field={field}
                          value={values[name]}
                          error={errors[name]}
                          onChange={handleChange}
                        />
                      </div>
                    )
                  })}
                </div>
              </SectionWrapper>
              <SectionSeparator />
            </div>
          )
        })}

        {/* Submit buttons */}
        <div className="flex w-full flex-col gap-6 pt-6">
          {showFeeNotice && formattedApplicationFee && (
            <ApplicationFeeNotice amount={formattedApplicationFee} />
          )}
          <div className="flex w-full flex-col gap-4 md:flex-row md:items-center md:justify-between">
            <ButtonAnimated
              loading={isDraftPending}
              disabled={isSubmitPending}
              variant="outline"
              type="button"
              onClick={handleDraft}
              className="w-full md:w-auto"
            >
              {t("form.save_draft")}
            </ButtonAnimated>
            {isMultiStep && mergedSections.length > 1 ? (
              <div className="flex w-full flex-col gap-2 sm:flex-row sm:items-center sm:justify-end">
                <ButtonAnimated
                  type="button"
                  variant="outline"
                  disabled={isFirstStep || isSubmitPending || isDraftPending}
                  onClick={() => setCurrentStep((s) => Math.max(s - 1, 0))}
                  className="w-full sm:w-auto"
                >
                  <ChevronLeft className="h-4 w-4" />
                  {t("common.back")}
                </ButtonAnimated>
                {isLastStep ? (
                  <ButtonAnimated
                    loading={isSubmitPending}
                    disabled={isDraftPending || isFeePaymentPending}
                    type="submit"
                    className="w-full sm:min-w-[11rem] sm:w-auto"
                  >
                    {submitLabel}
                  </ButtonAnimated>
                ) : (
                  <ButtonAnimated
                    type="button"
                    disabled={isSubmitPending || isDraftPending}
                    onClick={() =>
                      setCurrentStep((s) =>
                        Math.min(s + 1, mergedSections.length - 1),
                      )
                    }
                    className="w-full sm:w-auto"
                  >
                    {t("common.continue")}
                    <ChevronRight className="h-4 w-4" />
                  </ButtonAnimated>
                )}
              </div>
            ) : (
              <ButtonAnimated
                loading={isSubmitPending}
                disabled={isDraftPending || isFeePaymentPending}
                type="submit"
                className="w-full md:min-w-[11rem] md:w-auto"
              >
                {submitLabel}
              </ButtonAnimated>
            )}
          </div>
        </div>
      </form>
      <ProgressBar progress={progress} />
    </>
  )
}
