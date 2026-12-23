import { Camera, Edit2, Loader2, User } from "lucide-react"
import Image from "next/image"
import { type ReactNode, useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import type { HumanSelfPublic } from "@/client"
import SelectForm from "@/components/ui/Form/Select"
import uploadFileToS3 from "@/helpers/upload"
import { useApplicationSchema } from "@/hooks/useApplicationSchema"
import { imageOptimization } from "@/lib/image-optimization"
import { useCityProvider } from "@/providers/cityProvider"
import { Button } from "../ui/button"
import { Card } from "../ui/card"
import { Input } from "../ui/input"
import { Label } from "../ui/label"

const DEFAULT_AGE_OPTIONS = ["18-24", "25-34", "35-44", "45-54", "55+"]
const DEFAULT_GENDER_OPTIONS = ["Male", "Female", "Non-binary", "Specify"]

const HumanForm = ({
  userData,
  isEditing,
  setIsEditing,
  handleSave,
  handleCancel,
  editForm,
  setEditForm,
  children,
}: {
  userData: HumanSelfPublic | null
  isEditing: boolean
  setIsEditing: (isEditing: boolean) => void
  handleSave: () => void
  handleCancel: () => void
  editForm: any
  setEditForm: (editForm: any) => void
  /** Closes the card, below the person's details. */
  children?: ReactNode
}) => {
  const { t } = useTranslation()
  const popupId = useCityProvider().getCity()?.id
  const { data: applicationSchema } = useApplicationSchema(popupId)
  const [isUploading, setIsUploading] = useState(false)
  const [specifyingGender, setSpecifyingGender] = useState(false)
  const ageOptions =
    applicationSchema?.base_fields.age?.options ?? DEFAULT_AGE_OPTIONS
  const genderOptions =
    applicationSchema?.base_fields.gender?.options ?? DEFAULT_GENDER_OPTIONS
  const currentAge = editForm.age ?? ""
  const currentGender = editForm.gender ?? ""
  const hasCustomGender =
    Boolean(currentGender) && !genderOptions.includes(currentGender)
  const canSpecifyGender = genderOptions.includes("Specify")
  const showGenderSpecify =
    canSpecifyGender && (specifyingGender || hasCustomGender)
  const hasRequiredNames = Boolean(
    editForm.first_name?.trim() && editForm.last_name?.trim(),
  )
  const canSave =
    hasRequiredNames &&
    (!showGenderSpecify ||
      (Boolean(currentGender.trim()) && currentGender !== "Specify"))
  const fileInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!isEditing) setSpecifyingGender(false)
  }, [isEditing])

  const genderLabel = (option: string) => {
    const key: Record<string, string> = {
      Male: "form.gender_male",
      Female: "form.gender_female",
      "Non-binary": "form.gender_non_binary",
      Specify: "form.gender_specify_own",
      "Prefer not to say": "form.gender_prefer_not",
    }
    return key[option] ? t(key[option]) : option
  }

  const profileFieldLabel = (field: "gender" | "age" | "residence") =>
    field === "gender" ? t("form.gender") : t(`profile.${field}`)

  const details = [
    { label: profileFieldLabel("residence"), value: userData?.residence },
    { label: profileFieldLabel("age"), value: userData?.age },
    {
      label: profileFieldLabel("gender"),
      value: userData?.gender && genderLabel(userData.gender),
    },
    { label: t("form.telegram"), value: userData?.telegram },
  ].filter((detail) => detail.value)
  const pictureUrl = editForm?.picture_url || userData?.picture_url

  const handleAvatarClick = () => {
    fileInputRef.current?.click()
  }

  const handleFileChange = async (
    event: React.ChangeEvent<HTMLInputElement>,
  ) => {
    const file = event.target.files?.[0]
    if (!file) return

    if (!file.type.startsWith("image/")) {
      alert(t("profile.image_invalid"))
      return
    }

    if (file.size > 5 * 1024 * 1024) {
      alert(t("profile.image_too_large"))
      return
    }

    try {
      setIsUploading(true)
      setIsEditing(true)
      const imageUrl = await uploadFileToS3(file)

      setEditForm({ ...editForm, picture_url: imageUrl })
    } catch (_error) {
      alert(t("profile.image_upload_error"))
    } finally {
      setIsUploading(false)
      if (event.target) {
        event.target.value = ""
      }
    }
  }

  return (
    <Card className="overflow-hidden">
      <div className="p-4 sm:p-6">
        <div className="flex items-center gap-4 sm:gap-6">
          <button
            type="button"
            aria-label={t("profile.change_photo")}
            aria-busy={isUploading}
            disabled={isUploading}
            onClick={handleAvatarClick}
            className="group relative size-18 shrink-0 rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 sm:size-24"
          >
            <span className="relative flex size-full items-center justify-center overflow-hidden rounded-full bg-muted">
              {pictureUrl ? (
                <Image
                  src={pictureUrl}
                  alt=""
                  fill
                  sizes="96px"
                  className="object-cover"
                  {...imageOptimization(pictureUrl)}
                />
              ) : (
                <User
                  aria-hidden="true"
                  className="size-8 text-muted-foreground sm:size-10"
                />
              )}
            </span>
            {/* Always visible: hardly anyone has a photo yet, and a hover-only
                hint never shows on touch screens. */}
            <span className="absolute -bottom-0.5 -right-0.5 flex size-7 items-center justify-center rounded-full border border-border bg-card text-foreground shadow-sm transition-colors group-hover:bg-muted sm:bottom-0 sm:right-0">
              {isUploading ? (
                <Loader2
                  aria-hidden="true"
                  className="size-3.5 animate-spin motion-reduce:animate-none"
                />
              ) : (
                <Camera aria-hidden="true" className="size-3.5" />
              )}
            </span>
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            onChange={handleFileChange}
            className="hidden"
          />

          <div className="min-w-0 flex-1">
            <h2 className="text-xl font-semibold leading-tight tracking-tight text-foreground [overflow-wrap:anywhere] sm:text-3xl">
              {userData?.first_name} {userData?.last_name}
            </h2>
            <p className="mt-1 text-sm text-muted-foreground [overflow-wrap:anywhere] sm:text-base">
              {userData?.email}
            </p>
          </div>

          {!isEditing && (
            <Button
              variant="outline"
              aria-label={t("profile.edit_profile")}
              onClick={() => setIsEditing(true)}
              className="shrink-0 self-start border-border bg-transparent px-3 text-foreground hover:bg-muted sm:px-4"
            >
              <Edit2 aria-hidden="true" />
              <span className="hidden sm:inline">
                {t("profile.edit_profile")}
              </span>
            </Button>
          )}
        </div>

        {!isEditing ? (
          details.length > 0 && (
            <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 sm:mt-6 sm:flex sm:flex-wrap sm:gap-x-12">
              {details.map((detail) => (
                <div key={detail.label} className="min-w-0 sm:max-w-xs">
                  <dt className="text-sm text-muted-foreground">
                    {detail.label}
                  </dt>
                  <dd className="text-foreground [overflow-wrap:anywhere]">
                    {detail.value}
                  </dd>
                </div>
              ))}
            </dl>
          )
        ) : (
          <div className="mt-6 space-y-8">
            <section className="space-y-4">
              <div>
                <h3 className="text-sm font-semibold text-foreground">
                  {t("profile.basic_information")}
                </h3>
                <p className="mt-1 text-sm text-muted-foreground">
                  {t("profile.basic_information_description")}
                </p>
              </div>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="first_name">
                    {t("form.first_name")}
                    <span className="ml-1 text-destructive" aria-hidden="true">
                      *
                    </span>
                  </Label>
                  <Input
                    id="first_name"
                    autoComplete="given-name"
                    required
                    aria-required="true"
                    value={editForm.first_name ?? ""}
                    onChange={(event) =>
                      setEditForm({
                        ...editForm,
                        first_name: event.target.value,
                      })
                    }
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="last_name">
                    {t("form.last_name")}
                    <span className="ml-1 text-destructive" aria-hidden="true">
                      *
                    </span>
                  </Label>
                  <Input
                    id="last_name"
                    autoComplete="family-name"
                    required
                    aria-required="true"
                    value={editForm.last_name ?? ""}
                    onChange={(event) =>
                      setEditForm({
                        ...editForm,
                        last_name: event.target.value,
                      })
                    }
                  />
                </div>
              </div>
              {!hasRequiredNames && (
                <output className="text-xs text-muted-foreground">
                  {t("profile.name_required_hint")}
                </output>
              )}
            </section>

            <section className="space-y-4">
              <div>
                <h3 className="text-sm font-semibold text-foreground">
                  {t("profile.additional_details")}
                </h3>
              </div>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="telegram">{t("form.telegram")}</Label>
                  <Input
                    id="telegram"
                    autoComplete="off"
                    value={editForm.telegram ?? ""}
                    onChange={(event) =>
                      setEditForm({ ...editForm, telegram: event.target.value })
                    }
                  />
                </div>
                <div className="space-y-1.5">
                  <SelectForm
                    id="gender"
                    label={profileFieldLabel("gender")}
                    value={showGenderSpecify ? "Specify" : currentGender}
                    placeholder={t("profile.select_option")}
                    options={[
                      { value: "__unset__", label: t("profile.not_specified") },
                      ...genderOptions.map((option) => ({
                        value: option,
                        label: genderLabel(option),
                      })),
                      ...(!canSpecifyGender && hasCustomGender
                        ? [{ value: currentGender, label: currentGender }]
                        : []),
                    ]}
                    onChange={(value) => {
                      if (value === "Specify") {
                        setSpecifyingGender(true)
                        setEditForm({
                          ...editForm,
                          gender: hasCustomGender ? currentGender : "",
                        })
                        return
                      }
                      setSpecifyingGender(false)
                      setEditForm({
                        ...editForm,
                        gender: value === "__unset__" ? "" : value,
                      })
                    }}
                  />
                  {showGenderSpecify && (
                    <div className="space-y-1.5">
                      <Label htmlFor="gender_specify">
                        {t("form.gender_specify")}
                      </Label>
                      <Input
                        id="gender_specify"
                        value={currentGender === "Specify" ? "" : currentGender}
                        onChange={(event) =>
                          setEditForm({
                            ...editForm,
                            gender: event.target.value,
                          })
                        }
                      />
                    </div>
                  )}
                </div>
                <SelectForm
                  id="age"
                  label={profileFieldLabel("age")}
                  value={currentAge}
                  placeholder={t("profile.select_option")}
                  options={[
                    { value: "__unset__", label: t("profile.not_specified") },
                    ...ageOptions.map((option) => ({
                      value: option,
                      label: option,
                    })),
                    ...(currentAge && !ageOptions.includes(currentAge)
                      ? [{ value: currentAge, label: currentAge }]
                      : []),
                  ]}
                  onChange={(value) =>
                    setEditForm({
                      ...editForm,
                      age: value === "__unset__" ? "" : value,
                    })
                  }
                />
                <div className="space-y-1.5">
                  <Label htmlFor="residence">
                    {profileFieldLabel("residence")}
                  </Label>
                  <Input
                    id="residence"
                    value={editForm.residence ?? ""}
                    onChange={(event) =>
                      setEditForm({
                        ...editForm,
                        residence: event.target.value,
                      })
                    }
                  />
                </div>
              </div>
            </section>

            <div className="flex justify-end gap-2">
              <Button
                variant="outline"
                onClick={handleCancel}
                className="border-border bg-transparent text-foreground hover:bg-muted"
              >
                {t("common.cancel")}
              </Button>
              <Button onClick={handleSave} disabled={!canSave}>
                {t("common.save")}
              </Button>
            </div>
          </div>
        )}
      </div>
      {children}
    </Card>
  )
}
export default HumanForm
