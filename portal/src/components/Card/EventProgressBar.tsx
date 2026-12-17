import { useTranslation } from "react-i18next"
import { useIsMobile } from "@/hooks/useIsMobile"

export type EventStatus =
  | "not_started"
  | "draft"
  | "pending_fee"
  | "in review"
  | "accepted"
  | "rejected"
  | "withdrawn"

interface EventProgressBarProps {
  status: EventStatus
}

const statusColor = (status: string) => {
  if (status === "in review") return "bg-blue-100 text-blue-800"
  if (status === "accepted") return "bg-green-100 text-green-800"
  if (status === "withdrawn") return "bg-red-100 text-red-800"
  if (status === "rejected") return "bg-red-100 text-red-800"
  if (status === "pending_fee") return "bg-amber-100 text-amber-800"
  return "bg-gray-100 text-gray-800"
}

export function EventProgressBar({ status }: EventProgressBarProps) {
  const { t } = useTranslation()
  const stages = [
    "not_started",
    "draft",
    status === "pending_fee" ? "pending_fee" : null,
    "in review",
    status === "not_started" ||
    status === "accepted" ||
    status === "in review" ||
    status === "draft" ||
    status === "pending_fee"
      ? "accepted"
      : status === "rejected"
        ? "rejected"
        : status === "withdrawn"
          ? "withdrawn"
          : null,
  ].filter(Boolean)

  const currentStageIndex = stages.indexOf(status)
  const progress = (currentStageIndex / (stages.length - 1)) * 100
  const isMobile = useIsMobile()

  const stageLabels = {
    not_started: "",
    draft: t("status.draft"),
    pending_fee: t("status.pending_fee"),
    "in review": t("status.in_review"),
    accepted: t("status.accepted"),
    rejected: status === "rejected" ? t("status.rejected") : null,
    withdrawn: status === "withdrawn" ? t("status.withdrawn") : null,
  }

  const statusLabel =
    status === "not_started" ? t("status.not_started") : stageLabels[status]

  if (isMobile)
    return (
      <span
        data-edgeos-part="badge"
        className={`ml-auto text-sm ${statusColor(status)} px-3 py-1 font-semibold rounded-full`}
      >
        {statusLabel}
      </span>
    )

  return (
    <div className="w-full max-w-3xl mx-auto space-y-2">
      <div className="relative">
        <div className="w-full h-2 bg-gray-200 rounded-full overflow-hidden">
          <div
            className="h-full transition-all duration-300 ease-in-out bg-green-500"
            style={{ width: `${progress}%` }}
          />
          {status === "rejected" && (
            <div
              className="h-full absolute top-0 bg-red-500 transition-all duration-300 ease-in-out"
              style={{
                width: `${96 / (stages.length - 1)}%`,
                left: `${((stages.length - 2) / (stages.length - 1)) * 100}%`,
              }}
            />
          )}
        </div>
        <div className="absolute top-0 left-0 w-full flex justify-between">
          {stages.map((stage, index) => (
            <div
              key={stage}
              className={`w-4 h-4 rounded-full -mt-1 border-2 border-white ${
                currentStageIndex > index
                  ? "bg-green-500"
                  : currentStageIndex === index && index !== 0
                    ? (status === "rejected" && index === stages.length - 1) ||
                      (status === "withdrawn" && index === stages.length - 1)
                      ? "bg-red-500"
                      : status === "pending_fee"
                        ? "bg-amber-400"
                        : "bg-green-500"
                    : "bg-gray-200"
              }`}
            />
          ))}
        </div>
      </div>
      <div className="relative w-full h-8">
        {stages.map((stage, index) => (
          <div
            key={stage}
            className="absolute text-xs text-muted-foreground text-center"
            style={{
              left: `${(index / (stages.length - 1)) * 100}%`,
              transform: "translateX(-50%)",
              width: "80px",
            }}
          >
            <span className={status === stage ? "font-bold" : ""}>
              {stageLabels[stage as keyof typeof stageLabels]}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}
