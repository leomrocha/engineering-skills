# Manual validation — Engineering Skills 0.5.23

Development pauses at this checkpoint. Leo owns the decision to approve, request a correction, or revise the plan. Record that decision below.

## Install and test the offline package

From a directory containing the downloaded ZIP, using Python 3 with SQLite FTS5:

```sh
python3 -m zipfile -t engineering-skills-0.5.23.zip
python3 -m zipfile -e engineering-skills-0.5.23.zip engineering-skills-0.5.23
cd engineering-skills-0.5.23
python3 -B scripts/package.py route structural-engineer --mode local-retrieval
python3 -B -m unittest discover -s tests -p test_installed_structural_footing.py -v
```

Inspect the package's independent expected values in the table below and compare to the actual calculation outputs. Read source edition, locator, applicability, calculation unit and missing facts beside each result. Use the synthetic cases under `kb/rework/depth/structural-footing-b2/` and `structural-floor-members/`. A missing numeric input or incompatible unit must not produce a usable design result. An actual unidentified site falls outside the published B2 example. A local authority and adopted edition must be established separately.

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

Test environment: Linux x86-64, Python 3.12.14, OpenSeesPy 3.8.0.0 (engine 3.8.0), LAMMPS Python wheel 2025.7.22.4.0 (engine 20250722), MPICH 5.0.2. Wheel hashes are in `benchmarks/wheel-SHA256SUMS`. Solver dependencies are optional and separately licensed. The ordinary installed skill tests use the bundled database offline.

```sh
python3.12 -m venv solver-env
solver-env/bin/python -m pip download --only-binary=:all: --no-deps -d wheels openseespy==3.8.0.0 openseespylinux==3.8.0.0 lammps==2025.7.22.4.0 mpich==5.0.2
(cd wheels && sha256sum -c ../benchmarks/wheel-SHA256SUMS)
solver-env/bin/python -m pip install --no-index --find-links wheels openseespy==3.8.0.0 lammps==2025.7.22.4.0 mpich==5.0.2
solver-env/bin/python -B benchmarks/opensees_axial.py
LD_LIBRARY_PATH="$PWD/solver-env/lib:$PWD/solver-env/lib/mpich" solver-env/bin/python -B benchmarks/lammps_pair.py
```

1. The synthetic elastic bar is 1,000 mm long, with 100 mm² area and 200,000 MPa modulus, horizontally loaded at 10,000 N. The left end is fixed and vertical movement is restrained at the right end. Check tip displacement against PL/(AE) = 0.5 mm and horizontal reaction against −10,000 N.
2. The synthetic two-particle LAMMPS check uses reduced LJ units, separation 1.5σ, cutoff 2.5σ, zero steps, fixed nonperiodic box boundaries, and no tail or shift. Compare total pair energy against 4[(1/1.5)^12 − (1/1.5)^6] = −0.3203365942785745 ε. The check exercises a potential evaluation only.
3. The ten software records cite documentation and example fixtures. The two executions above use independent synthetic inputs. Published benchmarks, offline case checks and runs of other solvers have separate status. Live chat, CAD integrations and production design qualification remain untested.

## Record Leo’s review

| Field | Record |
|---|---|
| Archive digest, OS, Python and test date | |
| Case, source edition, input values and units | |
| Expected result, observed result and tolerance | |
| Correction and affected resource/version | |
| Proposed plan change and follow-up test | |
| Owner decision and explicit instruction to resume | Pending |
