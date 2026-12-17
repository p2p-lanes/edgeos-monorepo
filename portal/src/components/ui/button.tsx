"use client"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"
import { Loader2 } from "lucide-react"
import React from "react"
import { cn } from "@/lib/utils"

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        // `portal-btn-primary` lets the theme's `data-button-style`
        // (soft / outline / gradient) restyle primary buttons only.
        default:
          "portal-btn-primary bg-primary text-primary-foreground shadow hover:bg-primary/90",
        destructive:
          "bg-destructive text-destructive-foreground shadow-sm hover:bg-destructive/90",
        outline:
          "border border-input bg-background shadow-sm hover:bg-accent hover:text-accent-foreground",
        secondary:
          "bg-secondary text-secondary-foreground shadow-sm hover:bg-secondary/80",
        ghost: "hover:bg-accent hover:text-accent-foreground",
        link: "text-primary underline-offset-4 hover:underline",
      },
      size: {
        default: "h-9 px-4 py-2",
        sm: "h-8 rounded-md px-3 text-xs",
        lg: "h-10 rounded-md px-8",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button"
    const isPrimary = variant === "default" || variant == null
    return (
      <Comp
        data-edgeos-part={isPrimary ? "button-primary" : undefined}
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    )
  },
)

interface ButtonAnimatedProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  children: React.ReactNode
  variant?: "default" | "outline" | "ghost" | "secondary"
  loading?: boolean
}

const ButtonAnimated: React.FC<ButtonAnimatedProps> = ({
  children,
  className,
  variant = "default",
  loading = false,
  ...props
}) => {
  // Hover lift, press and focus glow are plain CSS transitions: the same
  // feedback the motion version gave, without shipping an animation library
  // with every page that renders a button.
  return (
    <button
      data-edgeos-part={variant === "default" ? "button-primary" : undefined}
      {...props}
      disabled={loading || props.disabled}
      className={cn(
        "inline-flex items-center justify-center rounded-md text-sm font-medium transition-[color,background-color,border-color,box-shadow,scale] duration-200 hover:scale-[1.02] active:scale-[0.98] active:duration-100 focus:shadow-[0_0_0_2px_rgba(66,153,225,0.4)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:opacity-50 disabled:pointer-events-none",
        {
          "portal-btn-primary bg-primary text-primary-foreground hover:bg-primary/90":
            variant === "default",
          "border border-input bg-card text-card-foreground hover:bg-accent hover:text-accent-foreground":
            variant === "outline",
          "hover:bg-accent hover:text-accent-foreground": variant === "ghost",
          "bg-secondary text-secondary-foreground hover:bg-secondary/80":
            variant === "secondary",
        },
        "h-10 py-2 px-4 gap-2 items-center",
        className,
      )}
    >
      {loading && <Loader2 className="size-4 animate-spin" />}
      {children}
    </button>
  )
}

Button.displayName = "Button"

export { Button, buttonVariants, ButtonAnimated }
