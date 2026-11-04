# LA PlanCheck — web

Next.js 15 (app router) report UI for the LA PlanCheck API. **Pre-check, not approval.**

```bash
pnpm install
cp .env.example .env.local      # NEXT_PUBLIC_API_URL, NEXT_PUBLIC_MAP_STYLE
pnpm dev                        # http://localhost:3000
pnpm typecheck && pnpm lint && pnpm test && pnpm build
```

- `/` address form with the three example sites, `/report?address=...` (or `?apn=...`), `/datasets`.
- `lib/api.ts` mirrors the `POST /feasibility` contract (`docs/dev/PHASE1_CONTRACTS.md` section 3).
- `lib/zoning.ts` holds the pure display helpers covered by `pnpm test` (vitest).
- shadcn/ui components live in `components/ui` (`components.json` is configured for `pnpm dlx shadcn@latest add <name>`).
- The map uses MapLibre GL with the style from `NEXT_PUBLIC_MAP_STYLE`; when the style cannot load
  it falls back to a plain background with just the parcel.
- `Dockerfile` builds the standalone server used by `docker compose --profile full up`.
