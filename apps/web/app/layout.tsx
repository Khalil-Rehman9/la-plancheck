import type { Metadata, Viewport } from "next";

import "./globals.css";
import { SiteHeader } from "@/components/SiteHeader";
import { TooltipProvider } from "@/components/ui/tooltip";

export const metadata: Metadata = {
  title: {
    default: "LA PlanCheck — pre-check, not approval",
    template: "%s · LA PlanCheck",
  },
  description:
    "Zoning and hazard pre-check for Los Angeles parcels, with LAMC citations. Not a permit approval.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="h-full">
      <body className="flex min-h-full flex-col">
        <TooltipProvider>
          <SiteHeader />
          <main className="flex-1">{children}</main>
          <footer data-site-footer className="print-hidden border-t">
            <div className="mx-auto flex max-w-6xl flex-col gap-1 px-4 py-4 text-xs text-muted-foreground sm:flex-row sm:items-center sm:justify-between">
              <span>LA PlanCheck is a pre-check, not approval. Verify with LADBS and ZIMAS.</span>
              <span>Zoning data: Los Angeles City Planning via LA GeoHub. Rules cite the LAMC.</span>
            </div>
          </footer>
        </TooltipProvider>
      </body>
    </html>
  );
}
