import { ShieldAlert } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

/** The report's disclaimer, shown at the top and bottom of every report. */
export function DisclaimerBanner({ text }: { text: string }) {
  return (
    <Alert className="border-amber-200 bg-amber-50/60 dark:border-amber-900 dark:bg-amber-950/40">
      <ShieldAlert aria-hidden="true" />
      <AlertTitle>Pre-check, not approval</AlertTitle>
      <AlertDescription>{text}</AlertDescription>
    </Alert>
  );
}
