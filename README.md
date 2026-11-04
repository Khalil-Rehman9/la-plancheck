# la-plancheck

AI plan pre-check for Los Angeles construction permits: site feasibility, drawing extraction, rules engine, submittal prep.

**Phase 1 (this repo today): "What can I build here?"** — type a City of Los Angeles address (or APN) and get
the parcel on a map, its zoning envelope (height, setbacks, floor area, density, parking, ADU), every overlay and
hazard flag (hillside, fire, fault, liquefaction, HPOZ, specific plan, coastal, CPIO/ICO, SB 9), and a Claude-written
plain-English summary that cites the Los Angeles Municipal Code (LAMC).

> This is a **pre-check, not an approval**. Final determinations are made by LADBS and Los Angeles City Planning.

Full setup instructions, architecture and data sources are being written as part of Phase 1; see `docs/`.
