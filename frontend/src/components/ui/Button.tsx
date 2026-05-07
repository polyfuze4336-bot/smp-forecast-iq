// ─────────────────────────────────────────────────────────────────────────────
// Button — Apple-inspired button primitive
// ─────────────────────────────────────────────────────────────────────────────

import { forwardRef } from "react";
import { clsx } from "clsx";
import { Loader2 } from "lucide-react";

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
type ButtonSize = "sm" | "md" | "lg";

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  icon?: React.ReactNode;
  iconPosition?: "left" | "right";
}

const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      className,
      variant = "primary",
      size = "md",
      loading = false,
      icon,
      iconPosition = "left",
      children,
      disabled,
      ...props
    },
    ref
  ) => {
    const base = [
      "inline-flex items-center justify-center gap-2 font-medium rounded-xl",
      "transition-all duration-200 active:scale-[0.97]",
      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:ring-offset-2 focus-visible:ring-offset-transparent",
      "disabled:opacity-40 disabled:cursor-not-allowed disabled:active:scale-100",
    ].join(" ");

    const variants: Record<ButtonVariant, string> = {
      primary: "bg-brand-600 hover:bg-brand-500 text-white shadow-sm",
      secondary:
        "bg-white/10 hover:bg-white/16 text-white border border-white/10 hover:border-white/20",
      ghost: "text-label-secondary hover:text-white hover:bg-white/8",
      danger: "bg-price-high/15 hover:bg-price-high/25 text-price-high border border-price-high/20",
    };

    const sizes: Record<ButtonSize, string> = {
      sm: "px-3 py-1.5 text-xs",
      md: "px-4 py-2 text-sm",
      lg: "px-6 py-3 text-base",
    };

    return (
      <button
        ref={ref}
        disabled={disabled || loading}
        className={clsx(base, variants[variant], sizes[size], className)}
        {...props}
      >
        {loading ? (
          <Loader2 size={14} className="animate-spin" />
        ) : (
          icon && iconPosition === "left" && icon
        )}
        {children}
        {!loading && icon && iconPosition === "right" && icon}
      </button>
    );
  }
);

Button.displayName = "Button";

export { Button };
