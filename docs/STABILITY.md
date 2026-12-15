# ANYstability in ANYmarine

## Training BULKER

Install a matching ANYstability wheel containing `anystability.reference.bulker`.
The app starts empty. Choose **Examples → Training BULKER** from the welcome
screen or **File → Examples**. **Ctrl+7** returns to Stability without loading
an example automatically.

### Follow a loading study

**New loading study** on the welcome screen or under **File → Vessel** starts
with the illustrative BULKER hull and lightship in both conditions. The
condition sets the cargo density. Use **Examples → Training BULKER** for
populated conditions or **Open vessel** to resume your own file.

| Step | What to do |
| --- | --- |
| Loading | Choose the condition. Add or remove cargo holds, tanks and fixed loads in their tabs. |
| 3D model | Inspect the arrangement. Check placement and overlaps before calculation. |
| Stability | Choose **Calculate stability** to obtain equilibrium and the GZ curve. The NAPA columns always describe the original preset. |
| Hydro | Choose automatic or manual radii, heading and mesh. Run hydro explicitly or select a retained run. |
| RAOs | Review amplitudes and phases. Check the reciprocity warning before using the curves. |
| Motion | Choose a period and play the vessel response or scrub the wave cycle. Without a matching response only waves are available after equilibrium. |

Use the numbered controls to revisit any step. Loading and Stability share
the same editor. The blue action follows the active condition. An asterisk
on **Save vessel** marks changed study data. **Jobs → Study run modes** lists
the steps for the current vessel. The **Vessel** menu also switches to other
studies or back to the mechanical project, which has separate run options.

### Several headings in one run

Open **Hydro** from the left toolbar or the vessel workflow. The setup,
run controls and results share the main window. **Mesh** on the left opens
the panel manager directly. Choose the inertia source and edit the **Wave
headings** table. Propagation angles range from 0° up to but excluding 360°.
Use up to 72 unique headings, including fractional degrees. Double-click a
cell, use **Add** or **Remove**, or choose a preset. Leave one row for a
single direction.

**Run all 5 headings** solves all five default rows. The button count follows
your table. Selecting a row changes the preview and the result shown after
the run. All rows run in order, each with its own ANYhydro time limit.
Cancellation, failure, timeout or a refused record discards the batch.
Only a complete, validated batch appears in the history.

Select a solved row or use the **Showing** list in Hydro, RAOs or Motion to
switch results without a rerun. **Edit headings…** returns to the table.
Changing the table, mesh or inertia clears the active plots until you run
again or restore a saved run. Saved vessels keep the active table, the selected heading and every
per-heading record, rechecked on opening. Older single-direction runs open
with their one solved row. **Rerun and compare** checks the whole table
and names the differing heading.

### Reproduce a calculation

Choose **Hydro → Run history**, select a run and press **Rerun and compare**.
Selection restores the mesh, heading and automatic tensor or manual radii.
The app checks the original loading and repeats equilibrium and GZ before
starting a new hydro solve. Untouched inputs retain their full stored
precision, even when a table shows fewer decimals.

A successful solve adds a run alongside the original. The dialog reports
an exact match only when the solver records agree, including the coefficients,
complex responses, reciprocity diagnostics, mesh and dataset hashes and backend
version. Otherwise it lists the fields that differ. A different numerical
environment can change the result. Agreement does not establish convergence.
The published NAPA columns are external comparisons, separate from these
calculations. Opening the built-in example itself starts with inputs only.

### Save and reopen a vessel

Use **Vessel → Save vessel** or **Ctrl+S** in the editor or linked views.
Use **Save vessel as** for a separate copy. Open a `.anyvessel` from the welcome
screen, **File → Vessel → Open vessel**, or **Ctrl+O** in the vessel workspace.
The project and analytical box have separate file formats.

A single file holds both current loading arrangements, the active condition,
live setting, equilibrium and GZ samples where calculated, hydro controls,
and completed runs for each current loading. In **Hydro**, select a
retained run to restore its heading, grid, inertia and curves. The file
contains complex responses, mass, restoring, added mass, damping, excitation
and diagnostics. It needs no temporary output directory. Opening checks the
loading model, analytical results and hydro equations without rerunning BEM.

Editing a loading invalidates that condition's previous runs. Save a copy
before editing to keep older loading variants. Finish or cancel a running job
before saving or opening. Failed or cancelled calculations are not results.
Version 1 uses checksummed JSON with a 32 MiB limit and atomic replacement.
The checksum detects accidental changes and does not authenticate the source.

### Loading arrangement and linked views

The active loading supplies the number of holds, tanks and loads. The five
holds and six tanks belong to the initial example only. Keep table rows,
drawings, inertia, equilibrium, hydro inputs and result displays tied to the
same snapshot when adding new examples.

Use **Add hold**, **Add tank** or **Add load** in the relevant tab. Select a
row and use **Remove selected** to delete it. Structural lightship stays in
the ledger. You can remove every hold and tank. The teaching model accepts
up to 64 rows per group. Each case keeps its own arrangement in memory.
**Restore preset** restores all original rows for that case. Saving the
mechanical project does not save the vessel.

Give each new entry a unique name. X runs forward from aft, Y is positive to
port and heights are above keel. New compartments are rectangular. Enter the
bottom, dimensions and cargo tonnes or ballast percentage. Cargo density comes
from the case. A fixed load is a point mass at the entered coordinates. Hover
over a compartment name for its dimensions. Check for overlaps yourself.

Opening the example explicitly, editing it or calculating stability links the
**Model**, **Waves** and **RAO** modes. The 3D model uses the loaded pose when
equilibrium succeeds. Run **Hydro** or select a retained run, then
choose a solved period in **RAO** and click **Animate response**. In **Waves**
use **Play motion** or drag the slider through one cycle. The six readouts
show offsets from the loaded equilibrium in metres and degrees.

Use **Wave height** to adjust the crest-to-trough height H from 0 to 20 m
during playback or while paused. **Reset to 2 m** restores the original 1 m
amplitude. This is a session display setting. It leaves the saved RAOs and
hydro inputs unchanged. Large heights illustrate linear scaling only.

The vessel and every load move together about the solver's virtual G.
Each global offset is (H/2) × Re{RAO × exp(−iωt)}. The
water shows the incident wave only. Motion is shown at true scale. Without
an active response the vessel stays at equilibrium. Changing the loading,
heading, inertia or mesh clears active motion and curves. Other completed
runs for the same loading remain selectable. **Return to project** restores
the separate mechanical workspace.

### Presets and comparison

Choose **Iron ore** or **Grain**, edit cargo in tonnes and ballast in percent.
The table shows percent of each hold's mass limit. The profile compares cargo
volumes with full grain. It draws the same equivalent mass boxes used for
inertia. They can overlap and do not represent structural bulkheads.
The plan shows the full tank footprints shaded by fill. P and S mean port
and starboard. Both projections scale independently to fit the display.
The loading snapshot supplies the hull outlines, dimensions, names, centres
and fills. An older owner without these inputs shows an update message.
**Restore preset**
resets only the selected case. **Calculate stability** runs once and **Live stability**
opts in to recalculation on changes. A refused or edited load clears old results.

The NAPA columns come from Henri Rautomäki (2022), appendices
[1](https://www.theseus.fi/bitstream/handle/10024/786787/Rautomaki_Henri.pdf?isAllowed=y&sequence=2#page=62)
and [2](https://www.theseus.fi/bitstream/handle/10024/786787/Rautomaki_Henri.pdf?isAllowed=y&sequence=2#page=73).
**Weight check** replays the original aggregate cargo with the published KM.
The editable model instead uses individual hold figures. These differ from the
aggregate by 0.99 t for grain and about 0.10 m in cargo KG for ore. Its hull,
ballast and partial-fill centres are illustrative. The deck and keel limit
the GZ curve. The example cannot verify the published peak or regulatory criteria.

### Hydro & RAO

Open [Mesh](PANEL_MODEL.md) to inspect, remesh, or export the current
equilibrium mesh. Use matching ANYgeometry, ANYmesher and ANYfileIO builds.
The local example supports custom strip counts, spacing and topology.

The local run requires ANYhydro 0.2.3 with Capytaine 3.0 and its dependencies.
Use the matching ANYstability build with `bulker.loading_inertia`.
**Auto · load model** updates the three radii in metres as you edit loads.
Choose wave propagation from +X toward +Y (180° head seas) and click
**Run** again for each new condition. Changing loads clears
the previous curves, cancels an active solve and clears manual overrides.

The auto values describe body axes through the actual CG. They are displayed
to three decimals. The worker independently rebuilds the complete unrounded
tensor including products of inertia, checks it against the submitted record
and rotates it into the spatial frame. The lightship density, equivalent cargo
prisms, static ballast shapes and point service loads are teaching assumptions.
The loading sheets alone cannot determine actual ship inertia. See the
ANYstability Training BULKER notes for the assumptions. Use **Manual** only
for separate loaded radii about principal axes aligned with the body axes.
The run files retain either the automatic estimate or the manual inputs, and
the result includes the 6 × 6 spatial mass matrix used by the solver.

The worker recomputes analytical equilibrium, panels the inclined prism,
verifies normals and checks displacement
and buoyancy balance before solving. It runs the direct backend with
one job and one thread at nine periods, 8–16 s, in deep water. It uses
the declared buoyancy-only chart stiffness about virtual G. The constant
free-surface approximation places effective gravity there, so it adds no
further moment. The dry inertia stays at actual G and is transformed to the
same reference, retaining translation–rotation coupling. Six global-axis
responses at virtual G use exp(−iωt) and unit incident wave amplitude.
Translations are m/m and rotations are rad/m in JSON, degrees/m on screen.
Phase is in degrees. There is no mooring, viscous damping, cargo motion,
forward speed or wave-current interaction.

**Section fine** defaults to 3,200 wetted and 1,536 lid panels. The Section
family keeps 32 longitudinal strips and refines across the beam and down the
side with cosine spacing. Graded also refines along the length. The two
3,584-panel options have different distributions. **Original** retains the
640-panel grid for quick comparisons. Changing grids clears the active curves.
Runs with at least 3,500 panels have a 360 s limit and smaller runs have 120 s.
The dialog links to a unique temporary directory
with inputs and logs, plus complex response JSON on success. Copy that folder
to keep it. Cancellation and input changes invalidate displayed results.
Always review reciprocity warnings. The nine samples do not resolve every
peak. Even when the defects fall below 2%, check complex response changes
across meshes, especially grain roll near 16 s. No vessel qualification is implied.

## Local-only setup

Private recipe3 assets are NOT shipped in wheels or source distributions. A normal
installed package without explicit local configuration shows an unavailable page;
the explicit legacy box remains usable. No ambient work-folder discovery occurs.
The reconstruction implementation is also private: install the separate local-only
`ANYstability-local-reference` add-on alongside the reviewed matching ANYstability
core. Its sole module preserves the original `anystability.reference.barge` import
path and exact implementation bytes without replacing core package files. Do not
publish this add-on. The public core's reference CLI routes refuse truthfully when
it is absent; analytical box/console and existing scientific gates are unchanged.

For a checkout, create a git-ignored `.anymarine-local.json` beside `run_gui.py`:

```json
{"schema_version": 1, "python": "C:/local/runtime/Scripts/python.exe", "reference_barge_path": "C:/private/recipe3"}
```

Use absolute existing paths to a reviewed matching installed runtime and the
private exact dataset. Do not commit this configuration or private assets. Run
`python run_gui.py` normally. The launcher selects this runtime before legacy
runtime discovery and exports `ANYMARINE_REFERENCE_BARGE_DIR` to the application,
Scripts child and coupled worker. It performs no pip install or download.
`ANYMARINE_PYTHON` and `ANYMARINE_REFERENCE_BARGE_DIR` explicitly override their
respective config values. An overridden stale path need not exist; all config
field types/path syntax still validate, and effective paths must exist without
symlink/junction traversal where supported. Invalid present config or explicit
paths refuse instead of falling back. Config is strict bounded JSON, never code.

For installed/headless use, set `ANYMARINE_REFERENCE_BARGE_DIR` explicitly; no
checkout config is read by the installed service. The local folder is validated
against the existing dataset/source/request identities. Explicit Open of a saved
study remains independent of this default and requires its `study.json` commit.
A portable saved study contains private records: keep its directory private too.

## Retained Stability workspace

Select **Saved studies & engineering** for the local reference study. This workspace uses
its own header and actions; the unrelated project tree and wave toolbar are hidden
and their previous visibility is restored when you leave Stability or Scripts.
Opening a view, changing modes and selecting a stored condition never calculates.

Choose **Floating equilibrium**, **Upright tank loading**, **Inclined loading**,
**Opposite-heel loading** or **Raked-end loading**. Only Floating equilibrium can
start a new coupled run. The other choices are saved loading states, not floating
equilibria. A visible result-origin label distinguishes saved evidence from an
attached run. **ILLUSTRATIVE** loads remain distinct from historical/as-built data.

- **Overview** shows mass, body-frame centre of gravity, heel/trim in degrees,
  body-origin height and tank loading. The original drawing supports Fit width,
  Fit page and bounded zoom with scrolling. Body-origin height is not draught.
- **Loading & results** shows the stored owner ledger, forces, physical moments
  and generalized equilibrium residuals with their frames and units.
- **Advanced** retains strict raw run controls, original diagnostics/identities,
  model-versus-drawing capacities and the upright calibration. Exact stored values
  remain available even where summary cards use rounded display units.

Run equilibrium, Cancel, Open and Save remain visible while changing views.
Cancel is available while a run is active. Editing controls clears paired summary
results; failed validation preserves the previous study/selection. The analytical
box remains an explicit secondary example, with a return action to this study.
Without local data, the start page offers Open study, Retry and the analytical
example; no private assets are discovered or bundled automatically.

Only WB1..WB8 store liquid; pump/voids are excluded. Model capacity estimates and
drawing capacities remain distinct. Upright fills use achieved-volume mass;
attitude/coupled states conserve target-volume mass. Aggregate mass includes liquid
once. Actual liquid CG captures redistribution; no additional FSM is added.
Missing stored quantities stay absent. Assumed reconstruction, unresolved capacity
basis and opening/closure limits remain recorded in the underlying study.

## Portable saved studies

Load local case, Open and selection use public typed ANYstability loaders and
request makers. They require ANYstability but do not import ANYgeometry or solve.
The private dataset identity is
`b42da7fa9a75689bf2a4d3b633dc22e96cfdd018bd03c82bb1e362353f263c89`.
Source/model snapshots, controls, targets, densities and request/result pairings
are checked together; independent valid envelopes are insufficient. Repeated
validation may reuse an exact-byte dataset with the same public validator
identities. Hashes bind integrity, not signatures or certification.

Save requires a NEW directory under an existing parent. Fixed portable files are
written atomically and `study.json` is the last commit marker. Failure can leave
a partial directory; explicit Open refuses it without a valid marker. Existing
destinations are not overwritten. Saved studies require no original work-folder
paths. Corrupt, stale, cross-recipe and unpaired results are refused.

## Explicit coupled Run

Only coupled supports a new Run. Review controls, enable reference-development
opt-in and select a NEW job directory. Controls may tighten tolerances or lower
caps; they cannot change fixed loading/model/domain or raise the original limits:
512 owner queries, 24 physical evaluations, six iterations and 90 seconds.
Editing invalidates paired results. Invalid edits preserve the old selection.

Run snapshots the study and invokes public `execute_coupled_request` in one child.
An independent parent watchdog enforces the captured deadline and bounded cleanup,
without relying on Qt polling. Cancel first requests cooperative cancellation,
then terminates the owned process where supported. Logs, partial journals, typed
causes and parent status remain. Unconfirmed termination stays supervised and
prevents close from dropping the worker. Late, cancelled, stale or refused replies
do not become successful GUI results. Cancellation cannot undo external effects.

The 20 October local integration separately verified fresh reference runs,
recorded Scripts replay and cooperative cancellation; its retained failures and
limits remain in the evidence record. The 21 October UI redesign uses cached
studies, synthetic jobs and installed UI/persistence checks, with no geometry
queries. Certified ANYgeometry delivery is forthcoming. The current interface
preserves existing provider admission and reference opt-in; a cached or reference
result does not itself establish certification or a continuous GZ claim.

## Headless public API

```python
from anymarine.services import ApplicationService
service = ApplicationService()
study = service.reference_barge_example()  # explicit local dataset; saved evidence only
print(service.reference_barge_view(study))
saved = service.save_reference_barge(study, "C:/work/new-reference-study")
opened = service.open_reference_barge("C:/work/new-reference-study")
assert opened.identity == saved.identity
# Explicit optional execution only:
# run = service.run_reference_barge(study, "C:/work/new-reference-run",
#                                   allow_reference=True)
# study = run.finish()  # bounded wait; typed refusal on non-success
```

See `examples/reference_barge_workflow.py`. `reference_barge_controls` creates a
checked immutable study; `select_reference_barge_case` selects saved evidence.
`attach_reference_barge_result` accepts only a matching converged public result
with accepted loading. Partial/refused worker evidence stays separate. Public
owner `coupled_loading_condition(..., allow_reference=True)` supplies the ledger;
ANYmarine does not recreate liquid MassItems or equilibrium mathematics.

## Main-window Scripts section

**Scripts / Ctrl+6** embeds the optional console. Selecting it loads the widget;
its isolated persistent interpreter starts only on explicit Run. The initial
script opens saved recipe3 evidence through ApplicationService. Loading or copying
text and inserting recorded GUI actions never executes it.

The separate Stability GUI action recording captures Load/Open, controls,
Select/Save, Run/completion/cancel and refused attempts. Exact snapshots and paths
are recorded, not live widget objects. Dirty controls precede selection. Successful
completion records `barge_study = barge_run.finish()` before Save; replay compares
the new study identity dynamically rather than requiring identical elapsed times. Save records a per-path identity binding; later Open of that unchanged GUI-saved path uses its replay-generated binding. Externally supplied or changed artifacts keep literal pins. Each recording preamble resets the binding map, including in a persistent Scripts interpreter.
Change NEW output paths before replay. Child execution does not update the live
GUI study implicitly. Recording covers stability actions, not every marine action.

Submission history preserves failed text and submissions from before namespace
reset. Its combined editable .py source may need repair and is not guaranteed
reproducible replay. Run is trusted arbitrary Python, not a sandbox or undo.
Accepted app close stops owned sessions; rejected close preserves app timers.
Owner console documentation describes output and descendant-cleanup limitations.

## Explicit legacy analytical box

The Legacy analytical box tab and File / Examples / ANYstability analytical box
menu retain the independent earlier study. That menu focuses the legacy tab,
leaving recipe3 unchanged. It uses a 20 x 10 x 4 m box with illustrative dry loads
and four full fixed-CG tanks. Old saved studies, public APIs and standalone
StabilityDialog remain available. Only this route uses the S1 analytical-box solve.

```powershell
anymarine stability-info
anymarine stability-example --path C:\work\box-stability
anymarine run-stability --project C:\work\box-stability --allow-reference
python examples/stability_workflow.py --out C:\work\another-box --allow-reference
```

These commands concern the box, not recipe3. Full fixed-CG box tanks do not imply
partial-tank/free-surface or general hull admission.

## Optional installation

Install reviewed compatible ANYstability and ANYmarine wheels into a chosen
environment (`ANYmarine[stability,gui]` for Qt). The public reference readers,
request makers and accepted-loading helper are required; a version string alone
is not artifact proof. Missing/incompatible providers show a diagnostic/Retry
page, while the marine shell and explicit legacy tab remain independently usable.
No live environment is upgraded automatically. Headless imports do not require Qt
or ANYgeometry. No physical or certified admission is added by this interface.

## Engineering equilibrium, GZ and retained reports

The existing saved reference study and all five loading conditions remain in the
Stability workspace. Its default **Equilibrium & GZ** tab uses the public
`anystability.services` workflow. The top **Run equilibrium** and Cancel actions
operate this engineering route; legacy service APIs and retained results remain
available for historical compatibility. The selected dry loading ledger, named WB liquid
quantities and densities are carried across; no analytical box is substituted.
The reference drawing, historical calibration and old equilibrium result remain
historical evidence. They do not certify a fresh engineering curve.

Use **Preview GZ** first. Free trim or a specified fixed trim, requested heel
range and visible global wall/query/evaluation/point caps define the calculation.
**Full GZ** exposes its larger limits before explicit execution. Advanced contains
provider wheel provenance, editable pose search bounds and optional critical
openings. The default search box uses ±R for body-origin height, where R is the
largest authored hull-vertex distance from the origin, heel ±80° and trim ±20°.
The old reference search box is preserved unchanged. The provider wheel defaults
from `ANYSTABILITY_OWNER_WHEEL` or installed distribution direct-URL metadata when
that local file exists. Missing providers remain explicit diagnostics.

Calculations run in an owned child process after an immutable input snapshot is
saved. On Windows, the parent assigns a kill-on-close process Job before opening
its execution gate. Cancel first requests cooperative cancellation, then stops
only that owned process tree after a bounded grace period. Structured phases,
counts, stdout/stderr and accepted-result checkpoints remain in the run directory.
Accepted checkpoints can be reopened without importing the geometry owner.

Input edits label retained results historical. History selection, paired JSON
save/open and report export use exact frozen input/result pairs. **Resume retained**
is available only for an unchanged incomplete GZ request with unspent wall,
query, evaluation and point limits. It passes the prior result to the public
service and subtracts spent wall time from parent supervision; it cannot renew
consumed limits. Starting another request is an explicit new calculation.

The native Qt chart shows retained samples in metres versus degrees. It draws
connections only across owner-resolved branch intervals, retains unresolved gaps,
and marks retained opening immersion observations. Hover displays sample values
and identities. Metrics distinguish hydrostatic GM from the moving-liquid GZ
slope. Unavailable continuous or downflooding metrics retain their reasons.
An empty opening inventory is a closed-envelope diagnostic, never an intact proof
or regulatory PASS.

**Open engineering**, **Save paired study** and static report export perform no
numerical execution. Reports use public retained-data HTML, Markdown, CSV, JSON
and SVG services. Scripts recording stores public service commands, local source
paths, selected condition, provider, frozen bounds and run limits. Recording does
not execute the script or package private source/model data. Replaying a recorded
Run explicitly launches that calculation; selecting/opening/reporting does not.


The independent-review transport repairs keep progress messages compact and retry
transient Windows replacement locks. A dedicated background reader caches file
signatures and parses changed snapshots up to the public64MiB transport limit;
GUI polling performs no file I/O. Large saved studies are read in the background.
The separate lightweight watchdog enforces the owned hard deadline even while a
large snapshot is being parsed. Parent hard timeout is distinct from user Cancel;
the core reserves finalization time within the same overall wall limit.

Accepted-only checkpoints have `work.resumable=false`: work spent after the last
checkpoint is unknown after a hard kill, so those artifacts remain available for
inspection, saving and reports but cannot resume. Only final cooperative results
with an accounted work ledger can resume under unspent unchanged-request caps.
Preview prescribes four heels (range minimum, half minimum, half maximum, range
maximum); the accepted floating equilibrium supplies the fifth point. Opening
markers represent immersed intact-limiting openings whose closing state is not
closed. Closed or non-limiting openings do not receive downflooding markers.

The child public workflow receives the host's `execution_started_monotonic`
context, outside physical request identity, so snapshot preparation, launch and
imports consume the same wall cap. Resume debits prior accounted time once;
parent hard deadlines are unchanged. Resumability requires an explicit true flag,
including for older saved artifacts. Missing flags fail closed. Background display
compaction failures retain the output files and finish as an explicit refusal.
A three-second real subprocess regression uses only a harmless fake provider and
requires cooperative `DEADLINE_EXCEEDED`, a final returned receipt and no hard kill.
