import * as React from "react";
import { cva } from "class-variance-authority";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-medium",
  {
    variants: {
      variant: {
        default: "border-border text-muted-foreground",
        on: "border-ok text-ok",
        ok: "border-ok text-ok",
        warn: "border-warn text-warn",
        err: "border-err text-err",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

function Badge({ className, variant, ...props }) {
  return <div className={cn(badgeVariants({ variant, className }))} {...props} />;
}

export { Badge, badgeVariants };
