# OrcaWave in ANYmarine

Open **File > Open OrcaWave RAOs…** and choose a completed .owr or an exported
reference JSON. The Reference tab shows displacement RAOs for the selected
heading. Native reading needs OrcaWave, a working licence, the matching OrcFxAPI
Python wheel and the ANYhydro checkout containing anyhydro.orcawave. Install
ANYhydro with its orcawave extra for pressure import. Portable JSON opens without
Orcina. The viewer displays external results as unqualified reference data.

## CLI

Example for an 8 m by 4 m box with 1 m draft. Replace the mesh and properties
with your own. Each command can be used independently on existing files.

```text
anymarine orcawave create box.gdf case.owd --periods-s 4 6 8 --headings-deg 0 90 --radii-m 1.3 2.4 2.6 --cog-z-m -0.3 --depth-m 30
anymarine orcawave solve case.owd case.owr
anymarine orcawave raos case.owr reference.json
anymarine orcawave pressures case.owr fixed.json --body-id 0 --heading-deg 90
anymarine orcawave pressures case.owr total.json --body-id 0 --heading-deg 90 --composition total_with_source_motion
```

The generated free-floating single body references the original full, unsymmetrised
metre GDF. Keep that mesh available. OrcaWave derives mass and horizontal CG
from displacement. Radii are about CG. Depth defaults to infinite. For more
complex inputs use solve on a model prepared in OrcaWave. Use fresh output names.

## Python

`anymarine.orcawave` exposes create_model, solve_model, read_raos and read_pressures.
create_model also accepts an ANYhydro HydroPanelMesh and writes an adjacent GDF.
read_raos returns a validated single-body SI reference artifact about global zero.
Use anymarine.reference_comparison.motion_rao with source=0, heading and period
to get six complex values in m/m and rad/m under exp(-i omega t).

read_pressures returns an ANYhydro ImportedPressureBank (Pa/m) for one included
body and propagation heading. The CLI JSON reopens with
`ImportedPressureBank.from_dict(json.loads(path.read_text()))`. Select fixed
diffraction or total including source motion. If the file lacks pressure results,
enable panel pressure output in OrcaWave and recalculate. Pressure banks are
available through Python and the CLI. The GUI displays motions only.
