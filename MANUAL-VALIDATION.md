# Manual validation of an Engineering Skills package

[Engineering Skills](README.md) › [Sources, validation and direction](DOCUMENTATION.md#sources-validation-and-direction)

The project owner decides to approve, to request a correction or to revise the plan. The table at the end of this page records that decision.

## Install and test the offline package

The archive holds no database. The check of the worked values needs `kb/engineering/engineering.sqlite3` of a checkout: `KB_TEST_DB` names this file, and the tests read it without a change. `VERSION` is the version in the name of the archive. Run these commands in a directory that contains the ZIP and its `.sha256` receipt, with Python 3.12 or later and SQLite FTS5:

```sh
sha256sum -c engineering-skills-VERSION.zip.sha256
uv run --offline --no-sync python -m zipfile -e engineering-skills-VERSION.zip engineering-skills-VERSION
cd engineering-skills-VERSION
uv run --offline --no-sync python -B scripts/package.py route structural-engineer --mode local-retrieval
KB_TEST_DB=/absolute/checkout/kb/engineering/engineering.sqlite3 uv run --offline --no-sync python -B scripts/run_tests.py --fail-on-skip tests/engineering/test_installed_structural_footing.py
```

The last command names the database that it used. It ends with code 0 when the test ran and passed. A failed test, a skipped test or an absent database gives another code, and the report names the cause.

Inspect the package's independent expected values in the table below and compare to the actual calculation outputs. Read source edition, locator, applicability, calculation unit and missing facts beside each result. Use the synthetic cases under `kb/engineering/depth/structural-footing-b2/` and `structural-floor-members/`. A missing numeric input or incompatible unit must not produce a usable design result. An actual unidentified site falls outside the published B2 example. A local authority and adopted edition must be established separately.

| Worked check | Expected, using the stated inputs |
|---|---:|
| B2 service pressure | 1.05 MPa |
| B2 relative rotation using the reported 17 mm | (17/2)/6,000 = 0.0014166667, dimensionless |
| Elastic settlement with displayed B2 inputs | 2.772 mm |
| Slab self-weight using displayed equivalent fraction | 3.105 kN/m² |
| Slab midspan lever arm | 191.09 mm |
| Tensile reinforcement demand using rounded 191 mm | 471.806 mm²/m |
| Internal support reaction using displayed inputs | 88.4390625 kN/m |
| Fixed-end bending moment magnitude per metre | 0.102283 kN·m/m |

The publisher prints 88.5 kN/m for the internal support reaction. The rounded inputs give 88.4 kN/m to one decimal. B2's elastic calculation agrees with the printed final 2.8 mm, but the printed intermediate 0.0023 conflicts with the displayed arithmetic. The pressuremeter example supplies the 17 mm value used for the rotation calculation. See the two scope notes and JRC89037, printed pp. 21, 89–90, 140–142. [Publisher report](https://publications.jrc.ec.europa.eu/repository/handle/JRC89037)

## Reproduce the two local solver runs

Test environment: Linux x86-64, Python 3.12.14, OpenSeesPy 3.8.0.0 (engine 3.8.0), LAMMPS Python wheel 2025.7.22.4.0 (engine 20250722), MPICH 5.0.2. Wheel hashes are in `benchmarks/wheel-SHA256SUMS`. Solver dependencies are optional and separately licensed.

```sh
uv run python -B benchmarks/opensees_axial.py
uv run python -B benchmarks/lammps_pair.py
```

The solver libraries `openseespy`, `lammps` and `mpich` belong to the solver skills. `pyproject.toml` does not declare them. A missing library raises `ImportError`. Report it; do not install it. The wheel hashes in `benchmarks/wheel-SHA256SUMS` identify the tested wheels.

1. The synthetic elastic bar is 1,000 mm long, with 100 mm² area and 200,000 MPa modulus, horizontally loaded at 10,000 N. The left end is fixed and vertical movement is restrained at the right end. Check tip displacement against PL/(AE) = 0.5 mm and horizontal reaction against −10,000 N.
2. The synthetic two-particle LAMMPS check uses reduced LJ units, separation 1.5σ, cutoff 2.5σ, zero steps, fixed nonperiodic box boundaries, and no tail or shift. Compare total pair energy against 4[(1/1.5)^12 − (1/1.5)^6] = −0.3203365942785745 ε. The check exercises a potential evaluation only.
3. The ten software records cite documentation and example fixtures. The two executions above use independent synthetic inputs. Published benchmarks, offline case checks and runs of other solvers have separate status. Live chat, CAD integrations and production design qualification remain untested.

## Record the review of the project owner

| Field | Record |
|---|---|
| Archive digest, OS, Python and test date | |
| Case, source edition, input values and units | |
| Expected result, observed result and tolerance | |
| Correction and affected resource/version | |
| Proposed plan change and follow-up test | |
| Owner decision and explicit instruction to resume | Pending |
