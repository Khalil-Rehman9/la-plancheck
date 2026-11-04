import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { ReportAdu } from "@/lib/api";
import { CitationChip } from "./CitationChip";
import { EnvelopeRows } from "./EnvelopeTable";

/** ADU / JADU allowances for the parcel. */
export function AduCard({ adu }: { adu: ReportAdu }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Accessory dwelling units
          <Badge variant={adu.allowed ? "secondary" : "outline"}>
            {adu.allowed ? "ADU allowed" : "ADU not allowed by rule pack"}
          </Badge>
        </CardTitle>
        <CardDescription>
          State ADU law (Gov. Code 66310 et seq.) and LAMC 12.22 A.33 allowances as encoded in the
          rule pack.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {adu.items.length > 0 && (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-[40%]">Standard</TableHead>
                <TableHead>Value</TableHead>
                <TableHead>Citation</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <EnvelopeRows items={adu.items} />
            </TableBody>
          </Table>
        )}
        {adu.notes.length > 0 && (
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {adu.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        )}
        {adu.citation && <CitationChip citation={adu.citation} />}
      </CardContent>
    </Card>
  );
}
