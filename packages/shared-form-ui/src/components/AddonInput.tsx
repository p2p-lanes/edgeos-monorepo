import * as React from "react"
import { cn } from "../utils"

export interface AddonInputProps
  extends React.InputHTMLAttributes<HTMLInputElement> {
  addon?: string
  className?: string
  containerClassName?: string
}

const AddonInput = React.forwardRef<HTMLInputElement, AddonInputProps>(
  ({ className, addon, containerClassName, ...props }, ref) => {
    return (
      <div className={cn("flex w-full items-center", containerClassName)}>
        <div className="flex w-full rounded-md focus-within:ring-1 focus-within:ring-ring">
          {addon && (
            <span className="flex h-9 items-center rounded-l-md border border-r-0 border-input bg-muted px-3 text-sm text-muted-foreground">
              {addon}
            </span>
          )}
          <input
            data-edgeos-part="input"
            className={cn(
              "flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50",
              addon && "rounded-l-none",
              className,
            )}
            ref={ref}
            {...props}
          />
        </div>
      </div>
    )
  },
)
AddonInput.displayName = "AddonInput"

export { AddonInput }
