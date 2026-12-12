# Software and simulation source exchange (staged, not integrated)

This exchange contains source metadata, original paraphrases, bounded source-intake reasoning checks, and synthetic fixture inputs. It does not contain publisher files or solver input decks. No solver or simulation provider was run.

Nine additive publisher documents feed this exchange, plus one EnergyPlus source statement already present in the baseline. The existing EnergyPlus 8.3.0 Case 950FF report remains in the baseline under stable source ID `EP950FF-MINIMUM-ZONE-TEMPERATURE`; this package adds a consumer resource linked to it without duplicating its source statement. OpenStudio is represented by a new guide record.

The intake checks test whether an agent preserves source pin, locator, scope, no-run status, and no-source-bytes status. They do not test numerical model correctness. Numeric values quoted in source records are publisher-reported examples only. A missing unit remains missing; the Elmer and DAMASK examples explicitly lack a stated unit.

Publisher source terms vary. This exchange stores only bibliographic metadata, citations, and original paraphrase. The Code_Aster validation PDF states GNU FDL for that document. LAMMPS publishes GPLv2 for its software; this does not by itself license the docs. LAMMPS documents GPLv2 for software; that software license is not presumed to cover the manual. Elmer identifies GPL/LGPL components; its example source remains mutable at `devel`. NIST's OOF2 software notice permits copies under stated conditions, but that notice is not applied to separate documentation. For the other documentation where reuse terms were not found, no redistribution beyond metadata and original paraphrase is asserted.

`verify.py` exercises the package's deterministic resource evaluator directly against the staged cases; it does not import this exchange into SQLite, launch an agent, or run a solver. No independent content/rights review receipt is supplied, so integration remains pending.

Files: `seed.json` (9 additive source-publication statements), `resources.jsonl` (10 reasoning-check resources, including one link-only EnergyPlus resource), `cases.jsonl` (synthetic/documentation-intake cases with pass, fail, unknown and outside-scope branches), `worklist.jsonl` (source inventory), `verify.py` (local fixture verification). No `review.json` is supplied; integration is pending separate review and authorization after structural work completes.
