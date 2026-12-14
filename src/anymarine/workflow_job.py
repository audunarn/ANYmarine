"""Headless input preparation and native inspection for the study launcher."""
import json
from pathlib import Path
import sys


def panels(source, *, triangles=False):
    from anyfileio.marine_inputs import read_gdf
    from anymesher.marine_panels import index_wet_panels
    from anymesher.panel_inspection import panel_arrays, quality
    from anyhydro.hydrostatics_exact import immersed_volume_moments

    surface = index_wet_panels(*read_gdf(source), triangles=triangles)
    a = panel_arrays(surface)
    if quality(a)["degenerate"]:
        raise ValueError("Degenerate panel. Repair the source before preparing a model.")
    volume, moments = immersed_volume_moments(a.vertices, a.faces)
    return a, dict(volume_m3=volume, cb_m=(moments/volume).tolist(), panels=len(a.faces))


def prepare(source, settings):
    from anyfileio.panel_mesh import gdf_text, write_new
    from .orcawave import create_model
    import math

    a, info = panels(source, triangles=settings.get("triangles", False))
    density = float(settings["density"])
    output = Path(settings["output"]).absolute()
    if output.suffix.lower() != ".owd" or output.exists():
        raise ValueError("Choose a new .owd file")
    displaced = density*info["volume_m3"]
    if settings.get("expected") is not None and not math.isclose(
            displaced, settings["expected"], rel_tol=1e-8):
        raise ValueError(f"Known mass differs from the free-floating displacement of {displaced:,.6f} kg. "
                         "Adjust the waterline or density, or open an explicit general-body .owd.")
    if settings.get("loading"):
        from anystability.hydro_inputs import floating_mass, box_loading
        mass = box_loading(settings["loading"])
        equilibrium = floating_mass(info["volume_m3"], info["cb_m"], density)
        if not (math.isclose(equilibrium["mass_kg"], mass["mass_kg"], rel_tol=1e-8)
                and math.dist(equilibrium["cg_xy_m"], mass["cg_m"][:2]) <= 1e-7):
            raise ValueError("The loading does not balance this wet mesh. Adjust the waterline or loading, "
                             "or use a general-body .owd. No masses have been substituted.")
        radii, z = mass["radii_m"], mass["cg_m"][2]
    else:
        radii, z = settings["radii"], settings["cg_z"]
    # Freeze the evaluated, symmetry-expanded geometry beside the native file.
    mesh = output.with_suffix(".gdf")
    if mesh.exists():
        raise ValueError("The companion GDF already exists. Choose a new model name.")
    write_new(mesh, gdf_text(a, title="ANYmarine equilibrium wet hull"))
    try:
        create_model(mesh, output, periods_s=settings["periods"], headings_deg=settings["headings"],
                     radii_m=radii, cog_z_m=z, depth_m=settings.get("depth"), density_kg_m3=density)
    except Exception as exc:
        raise ValueError(f"{exc}. Retained {mesh}. Choose a new model name to retry.") from exc
    return dict(info, mass_kg=displaced, model=str(output), headings_deg=settings["headings"])


def execute(mode, source, settings):
    if mode == "prepare":
        return prepare(source, settings)
    if mode == "mass":
        from anystability.hydro_inputs import floating_mass
        _, info = panels(source, triangles=settings.get("triangles", False))
        return dict(info, **floating_mass(info["volume_m3"], info["cb_m"], settings["density"]))
    from anyfileio.marine_inputs import orcina_data, write_flex_table
    data = orcina_data(source, mode=mode, vessel=settings.get("vessel"))
    if mode == "flex":
        write_flex_table(settings["output"], data)
        return dict(output=settings["output"], count=len(data["directions"]))
    if mode == "restoring":
        from anystability.hydro_inputs import restoring_check
        data.update(restoring_check(data["matrix_si"], data["mass_kg"], data["gravity"]))
    return data


if __name__ == "__main__":
    try:
        action, path = sys.argv[1:]
        args = {} if action == "scan" else json.loads(sys.stdin.buffer.read())
        print(json.dumps(execute(action, path, args), allow_nan=False))
    except Exception as error:
        print(" ".join(str(error).split()) or type(error).__name__, file=sys.stderr)
        sys.exit(1)
