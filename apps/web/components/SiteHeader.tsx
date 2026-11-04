import Link from "next/link";
import { Database, FileCheck2, Ruler } from "lucide-react";

/** Small, neutral site header shown on every page. */
export function SiteHeader() {
  return (
    <header
      data-site-header
      className="print-hidden sticky top-0 z-40 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
      <div className="mx-auto flex h-12 max-w-6xl items-center justify-between gap-4 px-4">
        <Link href="/" className="flex items-center gap-2 text-sm font-semibold tracking-tight">
          <Ruler className="size-4" aria-hidden="true" />
          <span>LA PlanCheck</span>
          <span className="hidden font-normal text-muted-foreground sm:inline">
            — pre-check, not approval
          </span>
        </Link>
        <nav className="flex items-center gap-4 text-sm">
          <Link href="/" className="text-muted-foreground hover:text-foreground">
            Check a parcel
          </Link>
          <Link
            href="/plancheck"
            className="flex items-center gap-1 text-muted-foreground hover:text-foreground"
          >
            <FileCheck2 className="size-3.5" aria-hidden="true" />
            Plan check
          </Link>
          <Link
            href="/datasets"
            className="flex items-center gap-1 text-muted-foreground hover:text-foreground"
          >
            <Database className="size-3.5" aria-hidden="true" />
            Datasets
          </Link>
        </nav>
      </div>
    </header>
  );
}
