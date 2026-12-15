# Marine study examples

For your own files, use [Start a study](STUDY_START.md) to open a blank study. Choose panels, loading or existing results directly, or select a guided start.

File > Examples contains six primary studies. Historical demonstrations and the
local L01 comparison remain under Advanced examples. Loading creates unsaved
inputs and never executes a solver. Jobs > Study run modes reports input readiness
and opens existing public job routes; provider admission still applies.

1. **Training BULKER** opens the editable iron ore and grain conditions.
   Choose [**Mesh**](PANEL_MODEL.md) on the left toolbar to see the full hull,
   choose quad-first or triangle panels, generate the mesh and export to OrcaWave.
   Choose **Hydro** to edit the propagation headings and run the whole table.
   Select a completed row to see its six RAO plots. **Edit headings…** in
   RAOs or Motion opens the same table. See [multi-heading runs](STABILITY.md#several-headings-in-one-run).
   Use the [vessel workflow](STABILITY.md#save-and-reopen-a-vessel) to save
   both conditions and their calculated stability and hydro results.
2. **L01 single vessel:** local validated comparison geometry, actual mass, and
   reference RAOs/incident-wave animation. When available, full CG inertia is read
   from the local OrcaWave SI extraction, using parallel-axis translation of its
   full body-origin spatial mass matrix. Native dry motion uses the declared mass,
   starts at rest and omits body gravity and fluid loads; it is not seakeeping.
3. **L01 x2:** distinct body identities, placed side by side with 20 m transverse
   clearance. Each retains the original full mass. New interacting hydrodynamics
   are required: copying single-vessel RAOs into a multibody solve is invalid.
4. **L01 spread mooring:** four educational polyester lines, **1000 m rest length
   each**, two 500 m elements per line, anchors at **z=-200 m**, fairleads z=-5 m,
   950 m horizontal reach. EA=100 MN, dry mass=8 kg/m, diameter=0.10 m and axial
   damping=10 kN s per segment are declared assumptions, not calibrated rope data.
   The ~970 m initial chord is shorter than the rest length: initialization is
   slack and has no prescribed pretension. This coarse model does not establish
   catenary equilibrium, seabed contact, station keeping or qualified performance.
   A vessel buoyancy/restoring model is required for physical coupled equilibrium.
5. **Cylinder and bottom heave plate:** Jobs > Study run modes > Coupled hull +
   dipole plate coefficients runs the coupled, finite-frequency ANYhydro development
   backend in a separate process, with Cancel and a 120 s deadline. Its default
   mesh has 12 sectors, 3 vertical levels and 3 disk rings. The retained NetCDF
   contains all six coupled rigid-body modes and signed plate pressure jumps.
   The reference is the [2016 cylinder/heave-plate experiment](https://www.journalksnre.com/_PR/view/index.php?aidx=6137&bidx=487):
   60 mm cylinder diameter, 150 mm draft, 80 mm plate diameter, plate 65 mm below
   the keel. Its 2 mm physical plate is idealized here as zero thickness. Measured
   mass is retained; dry inertia is a declared assumption. No reproduction of the
   experiment's viscous damping or response is claimed. Infinite-depth coefficients
   are a development approximation to its finite-depth flume. Reciprocity and
   dissipation errors are retained in the artifact; scientific acceptance remains
   open. The existing general Capytaine backend still refuses unsupported sheets.
6. **Simple L01 tanks/stability:** opens a runnable analytical L01-based box with assumed full fixed-mass
   tanks. Actual source hull stability needs independently prepared owner geometry;
   the box approximation and physical limitations are explicit.

Licensed L01 assets are not shipped. The application finds the existing local
`ANYhydro/examples/L01 Default vessel/anymarine-prepared/reference_comparison.json`
(or asks for it). Set `ANYMARINE_L01_MASS_EXTRACTION` to override the full-mass path, or use
Study run modes > Choose local L01 full mass extraction. The default is
`C:/ANYworkspaceWork/anymarine-evidence/l01-default-vessel-20261015/l1_reference/orcawave_reference.json`.
The pure factory also accepts explicit `BodyMassProperties`; it never estimates
inertia from display geometry. If full inertia is absent native dynamics is
unavailable with an actionable diagnostic. Save retains native and mooring intent;
external reference plots must be reopened from their validated local comparison.

**ANYhydro source of the L01 single vessel (native refined-lid band, head sea).** The File > Examples > L01 single
vessel run uses the retained native ANYhydro case `native_direct_owner_gf_6rad_1diff_internal_lid_v1` (Gauss-Legendre 2,
2988 hull panels plus a mathematical internal lid at z=-0.1 m, depth 100 m, g=9.81): 32 frequencies, **heading 0 only**,
no new BEM solve. It is found in `ANYMARINE_L01_REFINED_DIR` (default
`C:/ANYworkspaceWork/anymarine-evidence/l01-refined-lid-20261106`), which holds `reference_comparison.json`,
`l01_refined_lid_coefficients.npz` and its `.binding.json`; `ANYMARINE_L01_REFERENCE_COMPARISON` (the older prepared
route, 24 periods x 9 headings, strip lid) takes precedence when set. Build the folder outside any repository:

```powershell
python -m anymarine.l01_native_adapter coefficients --raw coherent-raw.npz --raw-sha256 <pinned sha256> --audit AUDIT.json --extraction orcawave_reference.json --out-dir <dir>
python tools/reference_comparison.py --orcawave <extract dir> --body-name "L01 default vessel" --source <dir>/l01_refined_lid_raos.npz --native-grid --title "..." --out <dir>/reference_comparison.json
python -m anymarine.l01_native_adapter binding --coefficients <dir>/l01_refined_lid_coefficients.npz --audit AUDIT.json --extraction orcawave_reference.json --reference <dir>/reference_comparison.json
```

The adapter refuses an audit that is not passed, solve-free, full-band and of the expected recipe. AUDIT.json carries no hash of the raw file, so the audit is bound to the exact
raw file whose SHA-256 you pin; the binding step then refuses if the coefficients, extraction matrices or the
reference artifact's ANYhydro RAOs changed since preparation. Masked (OrcaWave-uncovered) periods are not plotted,
lines are not drawn across them, and the motion selector offers only periods the chosen source has. The binding records
recipe, request hash, audit hash and status, 0 new solves, and the coefficient, extraction and reference hashes; the run
checks them again. `--native-grid` puts OrcaWave on the 32-period grid by complex-linear interpolation in omega, only for
T = 4-22 s, flagged and never extrapolated. OrcaWave was run at 400 m depth and the ANYhydro band at 100 m, so
long-period differences (T above about 8 s) are partly depth, not method. Mass, inertia and restoring come from the
OrcaWave extraction (g=9.80665) while the coefficients use g=9.81. Development, unqualified; the owner accepted these
calculations on 2026-11-06 without a qualification claim.

The ANYhydro coefficients and their binding ship with the application in `src/anymarine/examples/l01-refined-lid/`
(24 KB, ANYhydro data only) and are used by default; the OrcaWave-derived `reference_comparison.json` and mass
extraction named in the binding stay in the local folder and are never committed. Without them the example reports
"L01 RAO inputs unavailable" in the diagnostics and does not run the RAO calculation.

Advanced examples > Load L01 default vessel - OrcaWave vs ANYhydro opens the same native head-sea comparison when
the folder holds a valid artifact. `ANYMARINE_L01_REFERENCE_COMPARISON`, when set, takes precedence; the older
four-source prepared comparison is shown only if the native one is absent or fails validation (the diagnostics log
says which one is shown).

Physical linear response requires matched coefficients and provenance via Jobs >
Import hydrodynamic inputs. The old synthetic linear job remains an explicitly
labelled Advanced development route; no cube coefficients are injected into L01.
The same study also links the existing RAO case workflow: register a case, calculate
an FD table or run its TD campaign. Their existing input and scientific gates apply.
HAMS field setup asks for a trusted explicit configuration. These examples and
all results remain development/unqualified; historical failed evidence is retained.

Headless cylinder run (compatible ANYhydro development backend required):

```powershell
python examples/cylinder_heave_plate_workflow.py coefficients.nc
python examples/cylinder_heave_plate_workflow.py hull-only.nc --without-plate
```

This route deliberately has no infinite-frequency limit or time-domain radiation
kernel. It does not synthesize either from the final finite-frequency sample.
