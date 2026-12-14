# Start a study

Use **Start a study…** on the welcome screen or the File menu. **Blank study**
opens with empty inputs and no exports selected. Enter mass data, loading,
periods and headings before or after choosing your first GDF. Use **+** to
add headings. Choose **Calculate displacement** when you need it.

You can also open a vessel, an existing model or results directly. A model
loads its heading grid and a simulation lists its vessels. Choose the outputs
you need, including pressures alone for ANYfem. No solve or stability check
starts automatically in the blank study. **Clear inputs** starts over and
leaves saved files intact.

The five optional starts below replace the current inputs with guided defaults.
Calculations and exports run separately from the desktop. Cancel stops the
current operation and keeps completed files.

| Starting point | Workflow | Next action |
| --- | --- | --- |
| Wet panels and known inertia | Panels + known mass | Choose a GDF, enter signed CG z and the three principal radii, then create the model and solve. An existing .owd skips preparation. |
| Wet panels without a mass model | Prepare mass | Check water density. Review displaced mass and horizontal CG. Supply vertical CG and radii or use the component loading table. |
| Loading and hydrodynamics | Stability + hydro | Open a saved vessel or Training BULKER, edit loading, balance, inspect panels and run Hydro. With a GDF or .owd, solve then select Calculate initial restoring. |
| Existing results | Extract results | Choose .owr, review body ID and headings and export RAOs, pressure banks or both. Choose .sim to export native vessel tables. |
| Existing hydrostatics | Check stability | Choose .owr or .sim, select the vessel if prompted, then calculate initial restoring. |

## Preparing a model

Use low-order WAMIT GDF in metres. The surface must be outward oriented,
split at the still waterline z = 0 and open there. Declared symmetry is
expanded. Entirely dry panels are excluded. Remove numerical lids and
split any waterline-crossing panels upstream. **Split quads into triangles**
changes the geometry approximation on warped surfaces. Recheck displacement.
The model and its expanded companion GDF need new names. Keep them together.

This route models a single free-floating body. Mass equals displaced volume
times water density. Horizontal CG coincides with horizontal CB. A supplied
mass is a consistency check. Use an explicit general-body .owd for other
conditions. Radii refer to axes through the CG parallel to the mesh axes.
Depth is positive in metres or blank for infinite water. Enter wave periods
in seconds. Add or remove heading columns with + and −. The solver may sort
the wave grid. Output pressure headings select a subset of solved directions.

The mesh cannot determine the actual mass distribution. **Use loading…**
computes properties from entered uniform rectangular masses, each counted
once. Enter kg and metres. For baseline heights enter the height of the
waterline above the baseline. Accepted positions are expressed in the mesh
frame. Loading mass and horizontal CG are checked against the wet surface
before model creation. A non-principal tensor requires a general-body model.
Changing any CG or radius field switches back to manual entry.

## Results only

For ANYfem choose **ANYfem · Pressures only**. Confirm the zero-based body
ID, pressure composition and required headings. Each JSON bank contains
one heading across frequencies. In ANYfem use the OrcaWave pressure source
dialog to open a bank. Fixed diffraction excludes source motion. Total
pressure includes source motion. Avoid double counting that contribution.

An OrcaFlex .sim contains vessel-type displacement tables for its stored
draught. The native JSON keeps the source convention and does not represent
a time-series fit. To import actual wave panel pressures use **Use companion
.owr…** and confirm the matching OrcaWave calculation. The single-body
OrcaWave RAO JSON can be opened in the ANYmarine viewer.

**Check stability** uses the selected hydrostatic restoring matrix. It
eliminates heave and reports coupled roll and pitch stiffness per unit
weight at the supplied datum. Verify equilibrium independently before
interpreting these quantities. They do not prove a finite-angle righting
curve, tank corrections or compliance. A complete loading study requires
compatible hull and loading data including relevant tank geometry.

## Workspace requirements

Use matching builds of ANYmarine, ANYmesher, ANYgeometry, ANYfileIO,
ANYhydro and ANYstability. Native solves and native file reads require
Orcina's matching Python API and licence. Previously exported JSON can be
read without opening an Orcina calculation. Development workflows only.
