# PRISM — Knowledge Engine (Vector DB)

Standalone Fortna / Rockwell **knowledge + semantic search** project (ChromaDB).

**PRISM** = Print-Reference Intelligent Search & Matching.

## Location

`C:\dev\worktree\PRISM`

## Launch

- Desktop: **PRISM**
- Or: `C:\dev\worktree\Launch-PRISM.bat`
- CLI: `Launch-RockwellVectorDatabase.bat` / `py Rockwell-Vector-Database.py stats|search|index|context`

## Suite

| App | Role |
|-----|------|
| **Site Forge** | Builds L5X; writes twin gaps + transport graphs here |
| **PRISM** | Indexes sites; powers Search / Site Twin propose |
| **ARGUS** | Live supervisor (future: cites PRISM for PE/tracking advisories) |

## Layout

| Path | Purpose |
|------|---------|
| `knowledge-corpus/` | Site folders (prints, I/O, L5X, FortnaPlus ingest) — **local, not for full GitHub** |
| `knowledge-corpus/<site>/twin/` | **Site twin** — `gaps.json`, `peers.json`, transport graph snapshot |
| `knowledge-corpus/<site>/generated/` | Autogen / ignition exports staged from Site Forge |
| `rockwell-vector-db/` | ChromaDB engine + collections |
| `dashboard/prism.html` | Electron UI |
| `desktop/` | Electron launcher |

## FortnaPlus ingest

Site Forge auto-stages RUN packages and autogen exports, then re-indexes.

Site Twin Phase 0:

- After **Export L5X** → `twin/gaps.json` (stubs, missing PE IO, blank merge PEs)
- After **Transport Apply** → `generated/transport/graph.json`

Set `FORTNA_PRISM_ROOT=C:\dev\worktree\PRISM` if needed.

## CLI tips

```bat
py Rockwell-Vector-Database.py search "Merge_2to1 PE_Clear" --json --limit 5
py Rockwell-Vector-Database.py context "photoeye jam for MERGE5" --json
```

Site Forge wraps these via `fortna_prism_twin.py` for the **Site Twin · Gaps** panel.

## GitHub

Code + config only. Large `knowledge-corpus` and Chroma collections are gitignored.
