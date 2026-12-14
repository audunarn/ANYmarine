# Panel model viewer and BULKER mesh editor

Open **File → Examples → Training BULKER → Panels…**. The same manager
opens from **Hydro → Panels…** and **Jobs → Manage panels…**. The preview
uses the active equilibrium. It shows the solver hull and numerical lid
separately from the equivalent volumes shown in the loading view.

1. Choose **Quad first** to retain quads except at the collapsed tips, or
   **Triangles only** to split each quad along its shorter diagonal.
2. Choose a resolution preset or **By size…**. Enter a nominal spacing in
   metres to compute end, midbody, beam and depth strip counts. Change any
   count directly. The saved recipe contains the resulting counts. Diagonals
   and tapered or graded edges can be longer than the nominal spacing.
3. Choose **Uniform** spacing or **Cosine** to cluster panels near the
   chines and waterline. Check the target panel count before **Remesh**.
4. Inspect individual panels and the **Mesh quality** tab. **Apply mesh**
   changes the current condition and keeps earlier runs in history.
   **Cancel** discards the preview. A saved run is displayed only if its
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

## MeshDialog

`MeshDialog(study, pose, profile, parent=None, *, backend="software")`.

1. The preview starts as `bulker_rao.panel_body(study, pose, profile)[0]`, so the
   loaded inclined frame is kept. The dialog never modifies `study` or `pose`.
2. Controls: preset, end strips per end, parallel strips, beam strips, depth strips
   and cosine grading. Editing only stages a recipe. The panel count and canonical
   key come from `mesh_profile` and `panel_count`. Invalid recipes (limits
   1 or more ends, parallel and depth strips, 2 or more beam strips, at most 256
   each, at most 12,288 panels in total) show the reason and cannot be meshed.
3. **Remesh** builds the staged recipe and validates it: panel count equals the
   recipe, no degenerate or over-shared panels, hull normals not flagged inward.
   On failure the last good preview stays and Apply stays off.
4. The comparison line shows hull, lid and total counts for the original and
   the preview.
5. **Apply mesh** is enabled only when the preview was built from exactly the
   current inputs and differs from the original profile. **Reset** restores
   the original; **Cancel** discards everything.

After acceptance `.profile` (str) and `.body` (`HydroBody`) hold the applied
result, and `applied(str)` is emitted. No solver is started.
