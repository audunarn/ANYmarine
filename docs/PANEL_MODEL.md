# Panel model viewer and BULKER mesh editor

Open **File → Examples → Training BULKER**, then choose **Mesh** on the left toolbar. The same manager
opens from **Hydro → Mesh** and **Jobs → Manage panels…**.

Before equilibrium is calculated, the viewer shows the full unmeshed hull
in vessel coordinates. Rotate it or change the view without running a study.
**Generate mesh** calculates equilibrium and builds the submerged hull and
numerical lid. **By size** also needs equilibrium to compute the strip counts.
If generation fails, the hull stays visible. Panel inspection and export
become available after a successful build.

1. Choose **Quad first** to retain quads except at the collapsed tips, or
   **Triangles only** to split each quad along its shorter diagonal.
2. Choose a resolution preset or **By size**. Enter a nominal spacing in
   metres and choose **Calculate counts** to fill the strip counts. Change any
   count directly. The saved recipe contains the resulting counts. Diagonals
   and tapered or graded edges can be longer than the nominal spacing.
3. Choose **Uniform** spacing or **Cosine** to cluster panels near the
   chines and waterline. Check the target panel count before **Generate mesh** or **Remesh**.
4. Inspect individual panels and the **Mesh quality** tab. **Apply mesh**
   changes the current condition and keeps earlier runs in history.
   Switching to Hydro and back keeps staged edits for the same condition,
   mesh profile and retained run. **Reset** discards those edits.
   A saved run is displayed only if its
   reconstructed hull and available lid hashes match.
5. Edit the heading table in **Hydro** and run the study. A batch with
   inconsistent mesh identities is rejected. A successful build alone does
   not establish numerical convergence.

**Create OrcaWave model…** exports the built preview as a single free-floating
body, with the active heading list and nine periods. Supply principal radii
about the CG aligned with the model axes and a signed CG elevation relative
to the waterline. The OrcaWave model uses displacement and horizontal CG
from the hull. It does not transfer the full inertia tensor or free-surface
correction. Use a new file name and keep the companion GDF at its saved
location. A vendor error can leave the GDF on disk. The licensed calculation
and results import are available via the existing `anymarine orcawave`
commands. OrcaWave can reorder the period and heading grids.

Outside the vessel workflow, **Jobs → Manage panels…** selects project
bodies and attached sheets at the supported reference pose. Preview a
four-way subdivision of each original hull and lid triangle together.
Project geometry remains triangular. Bound inputs, fixed lid policies,
assigned surfaces, and active jobs prevent application. Results remain
in history with their normal staleness checks. Project triangles are not
assumed to be an exportable wet hull.

## Dependencies and ownership

Use a Python 3.14 environment with matching workspace sources for the new
owner modules until published packages include them. The panels extra
lists dependencies. The viewer also needs the GUI dependencies. BULKER
needs the matching stability model and the local solver needs Capytaine.

| Module | Role |
| --- | --- |
| `anygeometry.marine_prism` | Physical envelope, waterline and compartment geometry |
| `anymesher.marine_panels` and `panel_inspection` | Sizing, discretisation, subdivision and diagnostics |
| `anyfileio.panel_mesh` | GDF and inspection data serialisation |
| ANYhydro | Solver records, hydrostatics, BEM, native OrcaWave bridge |
| ANYstability | Loading and equilibrium |
| ANY3dView | Interactive rendering |
| ANYmarine | Study controls, history, preview, checks and project edits |

## PanelView

`PanelView(parent=None, *, backend="software")`, then `set_mesh(wet, lid=None)`.
Accepts any ANYhydro `HydroPanelMesh`: `vertices`, `faces` padded with `-1`,
`face_sizes`, `mesh_hash`, `outward_normals_verified`. An invalid mesh raises
`ValueError` and leaves the previous view in place.

- Hull (blue) and lid (amber) can be toggled separately. Edges are the real
  panel boundaries. Quad diagonals are never drawn. Normals are small needles
  at panel centres.
- Views: Iso, Top, Bottom, Side, End, Fit.
- Inspect by id: choose Hull or Lid and a one-based id. The panel is highlighted
  and its sides, area, edge lengths, edge ratio, warp, centre, normal and
  vertex coordinates are listed. `select_panel(role, id)` does the same from
  code and `selection_changed(role, id)` is emitted.
- Statistics per surface: panel, triangle, quad and vertex counts; area and
  edge min, mean and max; max/min edge ratio; quad warp; degenerate panels;
  free, shared and over-shared edges; unused vertices; the supplied mesh hash and
  a SHA-256 content hash of vertices, faces and sizes.

### Exports

Both refuse to overwrite (`FileExistsError`, existing file untouched).

- `export_gdf(path)`: full WAMIT GDF of the **wet hull only**. `ULEN 1`,
  `GRAV 9.80665`, `ISX ISY 0 0`. Triangles repeat the final vertex. The lid is
  never written. Degenerate panels or polygons beyond four sides are refused.
- `export_data(path)`: JSON record of hull and lid with units, zero-based vertex
  ids, one-based panel ids, connectivity, normals, centroids, areas, quality
  figures and both hash kinds. Not a solver input. `PanelView.units` (default
  `"m"`) labels lengths.

Vertex order is written as stored. Normals follow the right-hand rule on that
order. The GDF is correct for WAMIT only if the stored order is outward.

## Mesh workspaces

The main window displays **Mesh** in the central workspace. The left toolbar
and **Jobs → Manage panels…** open the same page. The active study determines
which inputs are available.

- **Vessel study.** `MeshWorkspace` starts with the unmeshed hull or rebuilds
  panels at the current equilibrium. Edits change the preview until you
  choose **Apply mesh**. Changing loading condition replaces the preview.
- **Project.** `ProjectMeshWorkspace` offers body and sheet inspection.
  Refinement is available for eligible bodies. The application rechecks
  the project and running jobs before applying any change.

A vessel recipe needs at least one strip at each end, midbody and depth,
and two across the beam. Each count is limited to 256, with at most 12,288
panels in total. Generation checks the expected count, rejects degenerate
panels and over-shared edges, and checks the hull orientation flag.
A failed build leaves the last good preview visible. Applying the mesh
updates Hydro without starting a solver.
