import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium transition-colors",
  {
    variants: {
      variant: {
        default: "bg-stone-900 text-stone-50",
        secondary: "bg-stone-100 text-stone-700 border border-stone-200/80",
        outline: "border border-stone-200 text-stone-600 bg-white",
        pending: "bg-amber-50 text-amber-800 border border-amber-200/80",
        accepted: "bg-emerald-50 text-emerald-800 border border-emerald-200/80",
        declined: "bg-stone-100 text-stone-500 border border-stone-200/80",
        score: "bg-stone-900 text-stone-50 font-mono text-[11px]",
      },
    },
    defaultVariants: {
      variant: "secondary",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <div className={cn(badgeVariants({ variant }), className)} {...props} />;
}
