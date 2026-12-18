"use client"

import { useMutation, useQueryClient } from "@tanstack/react-query"
import Image from "next/image"
import { useRouter, useSearchParams } from "next/navigation"
import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { ApiError, AuthService } from "@/client"
import { ButtonAnimated } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { isValidEmail, isValidLoginCode } from "@/lib/auth-validation"
import { imageOptimization } from "@/lib/image-optimization"
import { queryKeys } from "@/lib/query-keys"
import { getSafeReturnTo } from "@/lib/safe-return-to"
import { startSession } from "@/lib/session"
import { resolveThemeLogoUrl } from "@/lib/theme-logo"
import { cn } from "@/lib/utils"
import { useTenant } from "@/providers/tenantProvider"
import { useResolvedTheme } from "@/providers/themeProvider"

export default function AuthForm({
  layout = "split",
}: {
  /** `split` takes the right half next to the brand panel; `centered` and
   *  `minimal` fill their container. */
  layout?: "split" | "centered" | "minimal"
} = {}) {
  const { t } = useTranslation()
  const { tenantId, tenant } = useTenant()
  const resolvedTheme = useResolvedTheme()
  const branding = resolvedTheme.branding
  const logoUrl = resolveThemeLogoUrl(resolvedTheme, tenant?.logo_url)
  const loginHeadline = branding?.login_headline?.trim()
  const loginSubtitle = branding?.login_subtitle?.trim()
  const router = useRouter()
  const searchParams = useSearchParams()
  const queryClient = useQueryClient()

  const [email, setEmail] = useState("")
  const [code, setCode] = useState("")
  const [step, setStep] = useState<"email" | "code">("email")
  const [error, setError] = useState("")
  const [countdown, setCountdown] = useState(0)
  const timerRef = useRef<NodeJS.Timeout | null>(null)

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current)
    }
  }, [])

  const startCountdown = () => {
    setCountdown(60)
    if (timerRef.current) clearInterval(timerRef.current)
    timerRef.current = setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          if (timerRef.current) clearInterval(timerRef.current)
          return 0
        }
        return prev - 1
      })
    }, 1000)
  }

  const requestCodeMutation = useMutation({
    mutationFn: (data: { tenant_id: string; email: string }) =>
      AuthService.humanLogin({ requestBody: data }),
    onSuccess: () => {
      setStep("code")
      setCode("")
      startCountdown()
    },
    onError: (err) => {
      console.error("Failed to send verification code:", err)
      if (err instanceof ApiError) {
        setError(err.message || t("auth.failed_to_send_code"))
      } else {
        setError(t("auth.something_went_wrong"))
      }
    },
  })

  const verifyCodeMutation = useMutation({
    mutationFn: async (data: {
      email: string
      tenant_id: string
      code: string
    }) => {
      const result = await AuthService.humanAuthenticate({ requestBody: data })
      startSession(queryClient, result.access_token)
      return result
    },
    onSuccess: () => {
      if (timerRef.current) {
        clearInterval(timerRef.current)
        timerRef.current = null
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.profile.current })
      router.replace(getSafeReturnTo(searchParams.get("redirect")) ?? "/portal")
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          setError(t("auth.invalid_code"))
        } else if (err.status === 404) {
          setError(t("auth.code_expired"))
        } else {
          setError(t("auth.failed_to_verify"))
        }
      } else {
        setError(t("auth.network_error"))
      }
    },
  })

  const handleSendCode = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!tenantId) return

    if (!isValidEmail(email)) {
      setError(t("auth.invalid_email"))
      return
    }

    setError("")
    requestCodeMutation.mutate({
      tenant_id: tenantId,
      email: email.toLowerCase(),
    })
  }

  const handleVerifyCode = (e: React.FormEvent) => {
    e.preventDefault()
    if (!tenantId) return

    if (!isValidLoginCode(code)) return

    setError("")
    verifyCodeMutation.mutate({
      email: email.toLowerCase(),
      tenant_id: tenantId,
      code,
    })
  }

  const handleResend = () => {
    setCode("")
    setError("")
    handleSendCode()
  }

  const handleChangeEmail = () => {
    setStep("email")
    setCode("")
    setError("")
    if (timerRef.current) {
      clearInterval(timerRef.current)
      timerRef.current = null
    }
    setCountdown(0)
  }

  const isLoading =
    requestCodeMutation.isPending || verifyCodeMutation.isPending

  return (
    <div
      className={cn(
        "relative flex flex-col justify-center w-full p-4",
        layout === "split" && "md:w-1/2",
      )}
    >
      {/* The centered layout wraps this form in its own card, which carries
          the `login-card` hook instead. */}
      <div
        data-edgeos-part={layout === "centered" ? undefined : "login-card"}
        className="max-w-md w-full mx-auto space-y-8 md:my-12"
      >
        <div
          // Gentle float of the logo (CSS keyframes in globals.css). The
          // keyframes keep a 3D transform at every step, so the browser keeps
          // the logo on one compositing layer for the whole loop instead of
          // promoting and tearing it down on each pass, which left a grey
          // trail behind it on some drivers.
          //
          // Fixed box so the reserved space never depends on the logo that
          // loads (no layout shift), but wider than it is tall and paired with
          // `object-contain`: tenant logos are usually wide wordmarks, and a
          // square box with `object-cover` sliced their left and right edges
          // off. Contain letterboxes instead, so tall, square and wide logos
          // all render whole at the largest size that fits.
          className="relative h-[140px] w-full max-w-[220px] mx-auto mb-8 animate-auth-logo-float will-change-transform backface-hidden motion-reduce:animate-none"
        >
          {logoUrl ? (
            <Image
              src={logoUrl}
              alt={tenant?.name ?? "Logo"}
              className="object-contain"
              fill
              sizes="220px"
              {...imageOptimization(logoUrl)}
            />
          ) : (
            <div className="size-full rounded-lg bg-muted flex items-center justify-center">
              <svg
                aria-hidden="true"
                className="size-16 text-muted-foreground"
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth={1.5}
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="m2.25 15.75 5.159-5.159a2.25 2.25 0 0 1 3.182 0l5.159 5.159m-1.5-1.5 1.409-1.409a2.25 2.25 0 0 1 3.182 0l2.909 2.909M3.75 21h16.5A2.25 2.25 0 0 0 22.5 18.75V5.25A2.25 2.25 0 0 0 20.25 3H3.75A2.25 2.25 0 0 0 1.5 5.25v13.5A2.25 2.25 0 0 0 3.75 21Zm16.5-13.5h.008v.008h-.008V7.5Zm0 0a1.125 1.125 0 1 0-2.25 0 1.125 1.125 0 0 0 2.25 0Z"
                />
              </svg>
            </div>
          )}
        </div>
        <div className="animate-auth-fade-in motion-reduce:animate-none">
          <div className="text-center max-w-md mx-auto mb-4">
            <h2
              data-edgeos-part="page-title"
              className="mt-6 text-3xl font-bold text-foreground"
              style={{ textWrap: "balance" }}
            >
              {step === "email"
                ? loginHeadline || t("auth.sign_up_or_log_in")
                : t("auth.enter_verification_code")}
            </h2>
            <p
              className="mt-2 text-sm text-muted-foreground"
              style={{ textWrap: "balance" }}
            >
              {step === "email"
                ? loginSubtitle || t("auth.welcome_message")
                : t("auth.code_sent_to", { email })}
            </p>
          </div>

          {step === "email" ? (
            <form
              className="mt-4 space-y-6 max-w-xs mx-auto"
              onSubmit={handleSendCode}
            >
              <div>
                <Input
                  id="email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  placeholder={t("auth.email_placeholder")}
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value)
                    setError("")
                  }}
                  disabled={isLoading}
                  className="appearance-none rounded-md relative block w-full px-3 py-5 border border-border placeholder:text-muted-foreground text-foreground focus:outline-none focus:ring-ring focus:border-ring focus:z-10 sm:text-sm"
                />
              </div>
              <ButtonAnimated
                type="submit"
                disabled={isLoading || !email}
                className="group relative w-full flex justify-center py-2 px-4 border border-transparent text-sm font-medium rounded-md focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-ring disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isLoading ? (
                  <svg
                    aria-hidden="true"
                    className="animate-spin -ml-1 mr-3 h-5 w-5 text-current"
                    xmlns="http://www.w3.org/2000/svg"
                    fill="none"
                    viewBox="0 0 24 24"
                  >
                    <circle
                      className="opacity-25"
                      cx="12"
                      cy="12"
                      r="10"
                      stroke="currentColor"
                      strokeWidth="4"
                    />
                    <path
                      className="opacity-75"
                      fill="currentColor"
                      d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                    />
                  </svg>
                ) : (
                  t("common.continue")
                )}
              </ButtonAnimated>
            </form>
          ) : (
            <form
              className="mt-4 space-y-6 max-w-xs mx-auto"
              onSubmit={handleVerifyCode}
            >
              <div>
                <Input
                  id="code"
                  name="code"
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={6}
                  placeholder="000000"
                  value={code}
                  onChange={(e) => {
                    const val = e.target.value.replace(/\D/g, "").slice(0, 6)
                    setCode(val)
                    setError("")
                  }}
                  disabled={isLoading}
                  autoFocus
                  className="appearance-none rounded-md relative block w-full px-3 py-5 border border-border placeholder:text-muted-foreground text-foreground text-center text-2xl tracking-[0.5em] font-mono focus:outline-none focus:ring-ring focus:border-ring focus:z-10"
                />
              </div>
              <ButtonAnimated
                type="submit"
                disabled={isLoading || code.length !== 6}
                className="group relative w-full flex justify-center py-2 px-4 border border-transparent text-sm font-medium rounded-md focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-ring disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isLoading ? (
                  <svg
                    aria-hidden="true"
                    className="animate-spin -ml-1 mr-3 h-5 w-5 text-current"
                    xmlns="http://www.w3.org/2000/svg"
                    fill="none"
                    viewBox="0 0 24 24"
                  >
                    <circle
                      className="opacity-25"
                      cx="12"
                      cy="12"
                      r="10"
                      stroke="currentColor"
                      strokeWidth="4"
                    />
                    <path
                      className="opacity-75"
                      fill="currentColor"
                      d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                    />
                  </svg>
                ) : (
                  t("common.verify")
                )}
              </ButtonAnimated>
              <div className="flex flex-col items-center gap-2 text-sm text-muted-foreground">
                {countdown > 0 ? (
                  <p>{t("auth.resend_code_countdown", { countdown })}</p>
                ) : (
                  <button
                    type="button"
                    onClick={handleResend}
                    disabled={isLoading}
                    className="text-foreground underline hover:text-foreground disabled:opacity-50"
                  >
                    {t("auth.resend_code")}
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleChangeEmail}
                  disabled={isLoading}
                  className="text-muted-foreground hover:text-foreground disabled:opacity-50"
                >
                  {t("auth.use_different_email")}
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
      {error && (
        <div className="mt-6 max-w-md mx-auto mb-4 p-4 bg-destructive/20 border-l-4 border-destructive rounded-md animate-fade-in-down">
          <div className="flex">
            <div className="ml-3">
              <p className="text-sm text-destructive">{error}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
