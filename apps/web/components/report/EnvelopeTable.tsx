import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { EnvelopeItem, ReportEnvelope } from "@/lib/api";
import { groupEnvelope } from "@/lib/zoning";
import { CitationChip } from "./CitationChip";

/** "needs verification" badge for envelope rows the rule pack could not fully resolve. */
export function NeedsVerificationBadge() {
  return (
    <Badge
      variant="outline"
      className="border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200"
    >
      needs verification
    </Badge>
  );
}

/** Rows of envelope items: label, value text, citation and review status. */
export function EnvelopeRows({ items }: { items: EnvelopeItem[] }) {
  return (
    <>
      {items.map((item) => (
        <TableRow key={item.key}>
          <TableCell className="align-top font-medium">
            {item.label}
            {item.conditions && (
              <span className="block text-xs font-normal text-muted-foreground">
                {item.conditions}
              </span>
            )}
          </TableCell>
          <TableCell className="align-top whitespace-normal">
            {item.value_text}
            {item.notes && (
              // Inline rather than a hover tooltip, so keyboard and screen-reader users get the
              // caveats too (mirrors how `conditions` is shown in the first column).
              <span className="mt-1 block text-xs font-normal text-muted-foreground">
                {item.notes}
              </span>
            )}
          </TableCell>
          <TableCell className="align-top">
            <div className="flex flex-wrap items-center gap-1.5">
              <CitationChip citation={item.citation} />
              {item.review_status === "needs_verification" && <NeedsVerificationBadge />}
            </div>
          </TableCell>
        </TableRow>
      ))}
    </>
  );
}

/** Zoning envelope table grouped by category (lot, density, height, setbacks, ...). */
export function EnvelopeTable({ envelope }: { envelope: ReportEnvelope }) {
  const groups = groupEnvelope(envelope.items);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Zoning envelope</CardTitle>
        <CardDescription>
          Rule pack <span className="font-mono">{envelope.rules_pack}</span> v
          {envelope.rules_version}, effective {envelope.effective_date}. Computed by deterministic
          rules; each row cites the LAMC.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {groups.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No envelope rules apply to zone class {envelope.zone_class} in this rule pack.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-[40%]">Standard</TableHead>
                <TableHead>Value</TableHead>
                <TableHead>Citation</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {groups.map((group) => (
                <GroupRows key={group.category} category={group.category} items={group.items} />
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

function GroupRows({ category, items }: { category: string; items: EnvelopeItem[] }) {
  return (
    <>
      <TableRow className="bg-muted/50 hover:bg-muted/50">
        <TableCell colSpan={3} className="py-1.5 text-xs font-semibold tracking-wide uppercase">
          {category}
        </TableCell>
      </TableRow>
      <EnvelopeRows items={items} />
    </>
  );
}
