"use client"

import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import BadgesSection from "@/components/profile/BadgesSection"
import HeaderProfile from "@/components/profile/HeaderProfile"
import HumanForm from "@/components/profile/HumanForm"
import PopupsHistory from "@/components/profile/PopupsHistory"
import ProfileFigures from "@/components/profile/ProfileFigures"
import ProfilePeople from "@/components/profile/ProfilePeople"
import { Card } from "@/components/ui/card"
import { Loader } from "@/components/ui/Loader"
import useGetProfile from "@/hooks/useGetProfile"
import useGetProfileStats from "@/hooks/useGetProfileStats"
import { useCityProvider } from "@/providers/cityProvider"

export default function ProfileContent() {
  const { t } = useTranslation()
  const {
    profile,
    isLoading,
    error,
    updateProfile,
    isUpdating: _isUpdating,
    updateError: _updateError,
    refresh,
  } = useGetProfile()
  const { stats, isLoading: isStatsLoading } = useGetProfileStats()
  // Badges (and the public link that shows them) follow the popup in use.
  const badgesEnabled = useCityProvider().getCity()?.badges_enabled ?? false
  const [userData, setUserData] = useState(profile)
  const [isEditing, setIsEditing] = useState(false)
  const [editForm, setEditForm] = useState({
    first_name: userData?.first_name,
    last_name: userData?.last_name,
    telegram: userData?.telegram,
    gender: userData?.gender,
    age: userData?.age,
    residence: userData?.residence,
    picture_url: userData?.picture_url,
  })

  useEffect(() => {
    if (!profile) return
    setUserData(profile)
    setEditForm({
      first_name: profile.first_name,
      last_name: profile.last_name,
      telegram: profile.telegram,
      gender: profile.gender,
      age: profile.age,
      residence: profile.residence,
      picture_url: profile.picture_url,
    })
    if (!profile.first_name?.trim() || !profile.last_name?.trim()) {
      setIsEditing(true)
    }
  }, [profile])

  useEffect(() => {
    const handleAccountsLinked = async () => {
      await refresh()
    }

    if (typeof window !== "undefined") {
      window.addEventListener("accounts-linked", handleAccountsLinked)
      return () => {
        window.removeEventListener("accounts-linked", handleAccountsLinked)
      }
    }
  }, [refresh])

  const handleSave = async () => {
    const updated = await updateProfile({
      first_name: editForm.first_name ?? undefined,
      last_name: editForm.last_name ?? undefined,
      telegram: editForm.telegram ?? undefined,
      gender: editForm.gender ?? undefined,
      age: editForm.age ?? undefined,
      residence: editForm.residence ?? undefined,
      picture_url: editForm.picture_url ?? undefined,
    })
    if (updated) {
      setUserData(updated)
      setIsEditing(false)
    }
  }

  const handleCancel = () => {
    if (!userData) return
    setEditForm({
      first_name: userData.first_name,
      last_name: userData.last_name,
      telegram: userData.telegram,
      gender: userData.gender,
      age: userData.age,
      residence: userData.residence,
      picture_url: userData.picture_url,
    })
    setIsEditing(false)
  }

  if (!isLoading && !profile) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center h-full">
        <Card className="p-6 bg-card gap-2">
          <p className="text-muted-foreground text-center">
            {t("portal.no_profile")}
          </p>
          <p className="text-muted-foreground text-center">
            {t("portal.no_profile_contact")}
          </p>
          <p className="text-destructive text-center">{error}</p>
        </Card>
      </div>
    )
  }

  if (isLoading) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center h-full">
        <Loader />
      </div>
    )
  }

  return (
    <div className="flex-1 flex flex-col">
      {/* Header with CTAs */}
      <HeaderProfile />

      {/* Profile Content */}
      <div className="flex-1 bg-background px-4 pb-24 pt-4 sm:p-6 sm:pb-24">
        <div className="mx-auto max-w-5xl space-y-10">
          <HumanForm
            userData={userData}
            isEditing={isEditing}
            setIsEditing={setIsEditing}
            handleSave={handleSave}
            handleCancel={handleCancel}
            editForm={editForm}
            setEditForm={setEditForm}
          >
            <ProfileFigures stats={stats} isLoading={isStatsLoading} />
          </HumanForm>

          <PopupsHistory
            popups={stats?.popups ?? []}
            isLoading={isStatsLoading}
          />

          {badgesEnabled && <BadgesSection />}

          <ProfilePeople stats={stats} />
        </div>
      </div>
    </div>
  )
}
