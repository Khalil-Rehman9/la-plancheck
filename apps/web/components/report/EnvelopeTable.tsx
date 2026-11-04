import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { EnvelopeItem, ReportEnvelope, ReportZoning } from "@/lib/api";
import { envelopeDisplay } from "@/lib/report-summary";
import { formatFraction, groupEnvelope } from "@/lib/zoning";
import { cn } from "@/lib/utils";
import { CitationChip } from "./CitationChip";
import { SectionHeading } from "./SectionHeading";

/** Small "unverified" marker for a value not yet checked against the published code text. */
export function NeedsVerificationBadge({ className }: { className?: string }) {
  return (
    <span
      className={cn("inline-flex items-center gap-1 text-[11px] leading-4 text-warn", className)}
      title="Entered from the code text and not yet verified against the current LAMC"
    >
      <span className="size-1.5 rounded-full bg-warn" aria-hidden="true" />
      unverified
    </span>
  );
}

/** Rows of envelope items: standard, allowed value with its qualifier, code section. */
export function EnvelopeRows({ items }: { items: EnvelopeItem[] }) {
  return (
    <>
      {items.map((item) => {
        const { primary, qualifier } = envelopeDisplay(item);
        return (
          <TableRow key={item.key} className="hover:bg-transparent" data-envelope-row={item.key}>
            <TableCell className="w-[34%] py-3 pl-0 align-top whitespace-normal" data-col="Standard">
              <span className="text-sm font-medium">{item.label}</span>
            </TableCell>
            <TableCell className="py-3 align-top whitespace-normal" data-col="Allowed">
              <span className="tnum text-sm font-semibold">{primary}</span>
              {qualifier && (
                <span className="mt-0.5 block text-xs leading-5 text-muted-foreground">{qualifier}</span>
              )}
              {item.notes && (
                <details className="mt-1 text-xs leading-5 text-muted-foreground">
                  <summary className="cursor-pointer select-none underline-offset-4 hover:text-foreground hover:underline">
                    Authoring note
                  </summary>
                  <p className="mt-1 max-w-prose">{item.notes}</p>
                </details>
              )}
            </TableCell>
            <TableCell className="w-[22%] py-3 pr-0 align-top whitespace-normal" data-col="Section">
              <div className="flex flex-col items-start gap-0.5">
                <CitationChip citation={item.citation} />
                {item.review_status === "needs_verification" && <NeedsVerificationBadge />}
              </div>
            </TableCell>
          </TableRow>
        );
      })}
    </>
  );
}

interface EnvelopeTableProps {
  envelope: ReportEnvelope;
  zoning?: ReportZoning;
  id?: string;
}

/** Zoning envelope grouped by category: what the zone allows on this lot, with the LAMC section per row. */
export function EnvelopeTable({ envelope, zoning, id = "envelope" }: EnvelopeTableProps) {
  const groups = groupEnvelope(envelope.items);
  const unverified = envelope.items.filter((i) => i.review_status === "needs_verification").length;
  return (
    <section id={id} data-envelope={envelope.items.length} className="scroll-mt-20">
      <SectionHeading
        title="Zoning envelope"
        description={`What zone ${envelope.zone_class} allows on this lot, computed by the versioned rule pack. Each row cites the LAMC.`}
        aside={
          <span className="text-xs text-muted-foreground">
            Rule pack {envelope.rules_version} · effective {envelope.effective_date}
          </span>
        }
      />
      {unverified > 0 && (
        <p className="mb-3 flex items-center gap-2 text-xs text-muted-foreground">
          <span className="size-1.5 rounded-full bg-warn" aria-hidden="true" />
          {unverified === envelope.items.length
            ? "All values in this pack were entered from the code text and are awaiting verification against the current LAMC."
            : `${unverified} of ${envelope.items.length} values are awaiting verification against the current LAMC.`}
        </p>
      )}
      {zoning?.split_zoning && (
        <div className="mb-4 rounded-lg border bg-muted/40 px-4 py-3 text-sm">
          <p className="font-medium">Split zoning</p>
          <p className="mt-0.5 text-muted-foreground">
            The lot intersects more than one zone. The envelope uses the largest share; each part is
            governed by its own zone (LAMC 12.23 / 12.24, verify on ZIMAS).
          </p>
          <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
            {zoning.zones.map((z) => (
              <li key={z.zone_string} className="tnum">
                <span className="font-medium">{z.zone_string}</span>{" "}
                <span className="text-muted-foreground">{formatFraction(z.area_fraction)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {groups.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No envelope rules apply to zone class {envelope.zone_class} in this rule pack.
        </p>
      ) : (
        <div className="envelope-table rounded-xl border bg-card px-5">
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="h-10 pl-0 text-xs">Standard</TableHead>
                <TableHead className="h-10 text-xs">Allowed</TableHead>
                <TableHead className="h-10 pr-0 text-xs">Section</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {groups.map((group) => (
                <GroupRows key={group.category} category={group.category} items={group.items} />
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}

function GroupRows({ category, items }: { category: string; items: EnvelopeItem[] }) {
  return (
    <>
      <TableRow className="hover:bg-transparent">
        <TableCell
          colSpan={3}
          className="bg-transparent pt-4 pb-1 pl-0 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase"
        >
          {category}
        </TableCell>
      </TableRow>
      <EnvelopeRows items={items} />
    </>
  );
}
