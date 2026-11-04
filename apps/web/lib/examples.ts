/** The three contract test sites (docs/dev/PHASE1_CONTRACTS.md, "Fixtures and the three test sites"). */
export interface ExampleSite {
  id: string;
  name: string;
  address: string;
  hint: string;
}

export const EXAMPLE_SITES: readonly ExampleSite[] = [
  {
    id: "getty_house",
    name: "Getty House",
    address: "605 S Irving Blvd, Los Angeles, CA 90005",
    hint: "R1-1 in the Windsor Square HPOZ",
  },
  {
    id: "ennis_house",
    name: "Ennis House",
    address: "2607 Glendower Ave, Los Angeles, CA 90027",
    hint: "R1-1 hillside, very high fire hazard, historic",
  },
  {
    id: "venice_ofw",
    name: "Venice boardwalk",
    address: "2509 Ocean Front Walk, Los Angeles, CA 90291",
    hint: "RD1.5-1-O in the Coastal Zone / Venice specific plan",
  },
];
