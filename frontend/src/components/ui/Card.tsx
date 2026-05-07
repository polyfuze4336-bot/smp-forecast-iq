// ─────────────────────────────────────────────────────────────────────────────
// Card — Apple-inspired white card primitive (light-mode)
// ─────────────────────────────────────────────────────────────────────────────

import { forwardRef } from "react";
import { cn } from "@/lib/utils";

interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  variant?: "default" | "elevated" | "subtle" | "glass";
  interactive?: boolean;
  padding?: boolean;
}

const Card = forwardRef<HTMLDivElement, CardProps>(
  ({ className, variant = "default", interactive = false, padding = false, children, ...props }, ref) => {
    const variants = {
      default:  "bg-white border border-slate-200/80 shadow-sm",
      elevated: "bg-white border border-slate-200 shadow-md",
      subtle:   "bg-slate-50 border border-slate-200/60",
      glass:    "bg-white/70 backdrop-blur-xl border border-white/60 shadow-sm",
    };

    return (
      <div
        ref={ref}
        className={cn(
          "rounded-2xl transition-all duration-200",
          variants[variant],
          interactive && "cursor-pointer hover:-translate-y-0.5 hover:shadow-md active:translate-y-0",
          padding && "p-5",
          className
        )}
        {...props}
      >
        {children}
      </div>
    );
  }
);

Card.displayName = "Card";

function CardHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex items-center justify-between px-5 pt-5 pb-0", className)} {...props} />;
}

function CardTitle({ className, ...props }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h3 className={cn("text-sm font-semibold text-slate-900", className)} {...props} />;
}

function CardSubtitle({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("text-xs text-slate-500 mt-0.5", className)} {...props} />;
}

function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("px-5 pb-5 pt-3", className)} {...props} />;
}

function CardFooter({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("px-5 py-3 border-t border-slate-100 flex items-center justify-between", className)}
      {...props}
    />
  );
}

export { Card, CardHeader, CardTitle, CardSubtitle, CardContent, CardFooter };

