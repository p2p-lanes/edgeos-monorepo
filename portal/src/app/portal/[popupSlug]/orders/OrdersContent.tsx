"use client"

import { Download, FileText, Loader2 } from "lucide-react"
import { useState } from "react"
import { useTranslation } from "react-i18next"
import { toast } from "sonner"
import { OpenAPI, type PaymentPortalPublic } from "@/client"
import { PaymentFormResponses } from "@/components/payments/PaymentFormResponses"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { formatDate } from "@/helpers/dates"
import { formatCurrency } from "@/types/checkout"
import { type OrderStatus, projectOrders } from "./ordersProjection"

const statusVariant: Record<
  OrderStatus,
  "default" | "secondary" | "destructive"
> = {
  approved: "default",
  pending: "secondary",
  rejected: "destructive",
  expired: "secondary",
  cancelled: "secondary",
  unknown: "destructive",
}

function formattedAmount(value: string, currency: string) {
  const amount = Number(value)
  return Number.isFinite(amount) ? formatCurrency(amount, currency) : value
}

export function OrdersContent({
  payments,
  invoiceAvailable,
}: {
  payments: PaymentPortalPublic[]
  invoiceAvailable: boolean
}) {
  const { t } = useTranslation()
  const [downloadingId, setDownloadingId] = useState<string | null>(null)
  const orders = projectOrders(payments, invoiceAvailable)
  const downloadInvoice = async (paymentId: string) => {
    setDownloadingId(paymentId)
    try {
      const token =
        typeof OpenAPI.TOKEN === "function"
          ? await OpenAPI.TOKEN({ method: "GET", url: "" })
          : OpenAPI.TOKEN
      const tenantId = localStorage.getItem("portal_tenant_id")
      const headers: Record<string, string> = {}
      if (token) headers.Authorization = `Bearer ${token}`
      if (tenantId) headers["X-Tenant-Id"] = tenantId

      const response = await fetch(
        `${OpenAPI.BASE}/api/v1/payments/my/${paymentId}/invoice`,
        { headers },
      )
      if (!response.ok) throw new Error(`HTTP ${response.status}`)

      const blobUrl = window.URL.createObjectURL(await response.blob())
      const link = document.createElement("a")
      link.href = blobUrl
      link.download = `invoice-${paymentId}.pdf`
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      window.URL.revokeObjectURL(blobUrl)
    } catch (error: unknown) {
      console.error("Failed to download invoice:", error)
      toast.error(t("orders.download_invoice_error"))
    } finally {
      setDownloadingId(null)
    }
  }

  return (
    <section
      className="mx-auto max-w-6xl space-y-6 p-4 sm:p-6"
      aria-labelledby="orders-title"
    >
      <div>
        <h1
          data-edgeos-part="page-title"
          id="orders-title"
          className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl"
        >
          {t("orders.title")}
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {t("orders.description")}
        </p>
      </div>

      {orders.length === 0 ? (
        <Card className="px-6 py-10 text-center">
          <div className="mx-auto grid size-12 place-items-center rounded-full bg-muted">
            <FileText className="size-6 text-muted-foreground" />
          </div>
          <h2 className="mt-3 font-semibold">{t("orders.empty_title")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("orders.empty_description")}
          </p>
        </Card>
      ) : (
        <Card
          data-testid="orders-ledger"
          className="divide-y divide-border overflow-hidden"
        >
          {orders.map((order) => (
            <article
              key={order.id}
              className="grid gap-4 p-4 sm:grid-cols-[9rem_minmax(0,1fr)_auto] sm:items-start sm:p-5"
            >
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={statusVariant[order.status]}>
                    {t(`orders.status.${order.status}`)}
                  </Badge>
                  {order.provenance === "legacy" && (
                    <Badge variant="outline">
                      {t("orders.legacy_purchase")}
                    </Badge>
                  )}
                </div>
                {order.createdAt && (
                  <p className="mt-2 text-sm text-muted-foreground">
                    {formatDate(order.createdAt)}
                  </p>
                )}
              </div>

              <ul aria-label={t("orders.lines")}>
                {order.isApplicationFee && (
                  <li className="flex items-center justify-between gap-4 py-3 text-sm first:pt-0 last:pb-0">
                    <div>
                      <p className="font-medium">
                        {t("orders.application_fee")}
                      </p>
                      <p className="text-muted-foreground">
                        {t("orders.application_fee_description")}
                      </p>
                    </div>
                    <p>{formattedAmount(order.total, order.currency)}</p>
                  </li>
                )}
                {order.lines.map((line) => (
                  <li
                    key={line.id}
                    className="flex items-center justify-between gap-4 py-3 text-sm first:pt-0 last:pb-0"
                  >
                    <div>
                      <p className="font-medium">{line.name}</p>
                      <p className="text-muted-foreground">
                        {t("orders.line_quantity", { count: line.quantity })} ·{" "}
                        {line.category}
                      </p>
                    </div>
                    <p>{formattedAmount(line.unitPrice, line.currency)}</p>
                  </li>
                ))}
              </ul>

              <div className="flex items-end justify-between gap-3 sm:flex-col sm:items-end sm:text-right">
                <p className="text-xs text-muted-foreground">
                  {t("orders.total")}
                </p>
                <p className="text-xl font-semibold tracking-tight text-card-foreground">
                  {formattedAmount(order.total, order.currency)}
                </p>
                {order.invoiceAvailable && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={downloadingId === order.id}
                    onClick={() => downloadInvoice(order.id)}
                  >
                    {downloadingId === order.id ? (
                      <Loader2 className="size-4 animate-spin" />
                    ) : (
                      <Download className="size-4" />
                    )}
                    {t("orders.invoice")}
                  </Button>
                )}
              </div>
              <PaymentFormResponses
                collapsible
                paymentId={order.id}
                className="-mt-2 border-t-0 pt-0 sm:col-span-3"
              />
            </article>
          ))}
        </Card>
      )}
    </section>
  )
}
