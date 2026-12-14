"""Training BULKER single-heading frequency-domain development worker."""
import json
from math import isfinite, radians
from pathlib import Path
import sys

import numpy as np

from .linear_fd import continuous_reference

BODY = "bulker"
DOFS = ("surge", "sway", "heave", "roll", "pitch", "yaw")
PERIODS = tuple(range(16, 7, -1))
# Longitudinal taper strips per end, parallel strips, beam strips, depth
# strips, edge clustering. The same end points close the hull and the lid.
MESHES = {
    "original": (5, 22, 6, 4, False),
    "uniform": (8, 32, 9, 6, False),
    "graded1": (5, 22, 8, 6, True),
    "graded2": (8, 32, 12, 9, True),
    "graded3": (10, 44, 16, 12, True),
    "section1": (5, 22, 18, 10, True),
    "section2": (5, 22, 36, 20, True),
    "section3": (5, 22, 48, 26, True),
}
DEFAULT_MESH = "original"
MAX_PANELS = 12_288  # ANYhydro Capytaine adapter ceiling


def mesh_topology(profile):
    return "triangles" if isinstance(profile, str) and profile.startswith("tri1-") else "quad_first"


def mesh_profile(ends, middle, across, vertical, graded, *, topology="quad_first"):
    """Stable vessel/worker key for the complete prism discretisation."""
    counts = ends, middle, across, vertical
    if (not all(type(n) is int and 1 <= n <= 256 for n in counts)
            or across < 2 or type(graded) is not bool):
        raise ValueError("Use 1–256 strips per direction and at least two across the beam")
    if topology != "quad_first":
        from anymesher.marine_panels import panel_count as count
        if count(*counts, topology=topology) > MAX_PANELS:
            raise ValueError("Triangles exceed 12,288 panels. Choose a coarser preset or Quad first.")
        return f"tri1-{ends}-{middle}-{across}-{vertical}-{int(graded)}"
    if 2*(2*ends+middle)*(across+vertical) > MAX_PANELS:
        raise ValueError(f"Hull and lid exceed the {MAX_PANELS:,}-panel backend limit")
    for name, recipe in MESHES.items():
        if recipe == (*counts, graded):
            return name
    return f"prism1-{ends}-{middle}-{across}-{vertical}-{int(graded)}"


def mesh_parameters(profile):
    if type(profile) is str and profile in MESHES:
        return MESHES[profile]
    if type(profile) is str and len(profile) <= 25:
        parts = profile.split("-")
        if (len(parts) == 6 and parts[0] in ("prism1", "tri1") and parts[-1] in ("0", "1")
                and all(v.isascii() and v.isdigit() for v in parts[1:5])):
            recipe = (*map(int, parts[1:5]), parts[-1] == "1")
            if mesh_profile(*recipe, topology=mesh_topology(profile)) == profile:
                return recipe
    raise ValueError("Unknown Training BULKER mesh")


def panel_count(mesh):
    ends, middle, across, vertical, _ = mesh_parameters(mesh)
    if mesh_topology(mesh) == "triangles":
        from anymesher.marine_panels import panel_count as count
        return count(ends, middle, across, vertical, topology="triangles")
    return 2*(2*ends+middle)*(across+vertical)


PANEL_COUNT = panel_count(DEFAULT_MESH)
GRAVITY = 9.81
# Document/table guard only. Every heading is still one single-direction solve.
MAX_HEADINGS = 72


def valid_heading(value):
    """Canonical propagation degree: int when integral, else finite float, 0 <= h < 360."""
    if type(value) is int:
        return 0 <= value < 360
    return (type(value) is float and isfinite(value) and 0 <= value < 360
            and value != int(value))


def parse_headings(values):
    """Ordered, unique, canonical propagation degrees from numbers or table text."""
    if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
        raise ValueError("Headings must be a list of degrees")
    out = []
    for value in values:
        if type(value) is bool:
            raise ValueError("Heading must be a number")
        try:
            number = float(value.strip() if isinstance(value, str) else value)
        except (TypeError, ValueError):
            raise ValueError(f"Heading {value!r} is not a number") from None
        if not isfinite(number) or not 0 <= number < 360:
            raise ValueError(f"Heading {value} must be at least 0° and below 360°")
        number = int(number) if number == int(number) else number
        if number in out:
            raise ValueError(f"Heading {number}° is listed twice")
        out.append(number)
    if not 1 <= len(out) <= MAX_HEADINGS:
        raise ValueError(f"Choose between 1 and {MAX_HEADINGS} headings")
    return tuple(out)


def heading_spec(spec, heading):
    """Single-heading run inputs derived from batch inputs."""
    single = {key: value for key, value in spec.items() if key != "headings"}
    single["heading"] = heading
    return single


def body_frame(study, pose, mid):
    """Common equilibrium transform for the display and hydrodynamic body."""
    from anystability.conventions import Pose

    g = study.total
    rotation = np.array(Pose(pose.heel_rad, pose.trim_rad).rotation)
    lift = g.fsm_kg_m/g.kg
    virtual = np.array([g.x-mid, g.y, g.z+lift])
    origin = -rotation @ virtual
    origin[2] = -pose.draft*rotation[2,2]
    centre = origin + rotation @ virtual
    offset = -rotation[:,2]*lift
    return rotation, origin, centre, offset


def panel_geometry(study, pose):
    """Supply the equilibrium frame to the geometry owner."""
    from anystability.reference.bulker import LENGTH, BEAM, TAPER
    from anygeometry.marine_prism import WetPrism

    rotation, origin, centre, offset = body_frame(study, pose, LENGTH/2)
    shape = WetPrism.at_attitude(length=LENGTH, beam=BEAM, taper=TAPER, draft=pose.draft,
                                 heel=pose.heel_rad, trim=pose.trim_rad,
                                 rotation=rotation, origin=origin)
    return shape, rotation, centre, offset


def panel_body(study, pose, mesh=DEFAULT_MESH):
    """Build the solver's hull and numerical lid at equilibrium."""
    import anyhydro as hydro
    from anyhydro.hydrostatics_exact import immersed_volume_moments
    from anymesher.marine_panels import mesh_prism
    from anystability.reference.bulker import RHO

    g = study.total
    shape, rotation, centre, offset = panel_geometry(study, pose)
    recipe = mesh_parameters(mesh)
    hull, lid = mesh_prism(shape, resolution=recipe[:4], graded=recipe[4], max_panels=MAX_PANELS,
                           topology=mesh_topology(mesh))

    def adapt(surface, outward):
        try:
            return hydro.HydroPanelMesh(surface.vertices, surface.faces, surface.face_sizes,
                                        BODY, outward, ("training-bulker-prism-v1",), "")
        except hydro.HydroError as exc:
            raise ValueError(f"ANYhydro refused the panel model. {exc}") from exc

    wet, cap = adapt(hull, True), adapt(lid, False)
    volume, moments = immersed_volume_moments(wet.vertices, wet.faces)
    if (abs(volume*RHO-g.kg) > 1e-8*g.kg or
            np.linalg.norm(moments[:2]/volume-centre[:2]) > 1e-7):
        raise ValueError("Mesh does not balance the loaded study")
    body = hydro.HydroBody(BODY, "Training BULKER", wet, cap, tuple(centre),
                           tuple(centre+offset), hydro.body_dof_keys(BODY))
    return body, rotation, offset


def _principal_tensor(mass, radii):
    if (type(radii) not in (tuple,list) or len(radii) != 3 or
            any(type(v) not in (int,float) or not 0 < v <= 193 for v in radii)):
        raise ValueError("Enter three positive loaded radii of gyration in metres")
    squares = np.square(np.asarray(radii, dtype=float))
    if 2*max(squares) >= sum(squares):
        raise ValueError("Principal moments must satisfy the strict inertia triangle inequalities")
    return np.diag(mass*squares)


def automatic_inertia(study):
    """Reproducible, JSON-ready estimate. Never infer automatic mode from missing radii."""
    from anystability.reference import bulker
    if not hasattr(bulker, "loading_inertia"):
        raise ValueError("Update ANYstability to use automatic loading inertia")
    estimate = bulker.loading_inertia(study, allow_reference=True)
    return dict(model="training-bulker-distributed-v1", radii_m=list(estimate.radii),
                tensor_kg_m2=[list(row) for row in estimate.tensor],
                mass_kg=study.total.kg, cg_m=[study.total.x, study.total.y, study.total.z])


def _spatial_mass(mass, tensor, rotation, offset):
    """Kinetic energy at actual G pulled back to spatial axes at virtual G."""
    tensor = np.asarray(tensor, dtype=float)
    if (tensor.shape != (3,3) or not np.isfinite(tensor).all() or
            not np.array_equal(tensor, tensor.T)):
        raise ValueError("Invalid CG inertia tensor")
    moments = np.linalg.eigvalsh(tensor)
    if moments[0] <= 0 or moments[0]+moments[1] <= moments[2]:
        raise ValueError("Inertia tensor is not physically admissible")
    x,y,z = offset
    transform = np.eye(6)
    transform[:3,3:] = [[0,z,-y],[-z,0,x],[y,-x,0]]
    matrix = np.eye(6)*mass
    matrix[3:,3:] = rotation @ tensor @ rotation.T
    return transform.T @ matrix @ transform


def rigid_mass(mass, radii, rotation, offset):
    """Manual principal radii at the actual CG."""
    return _spatial_mass(mass, _principal_tensor(mass, radii), rotation, offset)


def loading_mass(study, spec, rotation, offset):
    if "inertia" in spec:
        estimate = automatic_inertia(study)
        if "radii" in spec or spec["inertia"] != estimate:
            raise ValueError("Inertia does not match the current loading")
        return _spatial_mass(study.total.kg, estimate["tensor_kg_m2"], rotation, offset)
    return rigid_mass(study.total.kg, spec.get("radii"), rotation, offset)


def solve(spec, *, coefficient_path=None):
    import anyhydro as hydro
    from anyhydro import hydrostatic_contract as contract
    from anystability.reference import bulker
    common = {"case","holds","ballast","heading"}
    if type(spec) is not dict or set(spec)-{"mesh", "layout"} not in (common | {"radii"}, common | {"inertia"}):
        raise ValueError("Incomplete or unexpected BULKER run settings")
    mesh = spec.get("mesh", "original")
    count = panel_count(mesh)
    heading = spec["heading"]
    if not valid_heading(heading):
        raise ValueError("Choose one wave propagation direction")
    options = {"layout": spec["layout"]} if "layout" in spec else {}
    study = bulker.load(spec["case"], spec["holds"], spec["ballast"], **options)
    pose = bulker.calculate(study, allow_reference=True)
    body, rotation, offset = panel_body(study, pose, mesh)
    m = loading_mass(study, spec, rotation, offset)
    request = hydro.HydroRequest(2*np.pi/np.array(PERIODS), [radians(heading)],
                                 np.inf, bulker.RHO, GRAVITY, False, False,
                                 {"method":"direct", "hydrostatic_contract":"attach"})
    limits = hydro.CapytaineExecutionLimits(max_total_panels=count,
                                           max_finite_omegas=len(PERIODS))
    ds = hydro.CapytaineBackend(execution_limits=limits).solve((body,), request)
    hydro.schema.validate_hydro_dataset(ds)
    contract.require_hydrostatic_composition(ds)
    source = contract.read_hydrostatic_contract(ds)
    if source.role != contract.ROLE_BUOYANCY_ONLY:
        raise ValueError("Expected buoyancy-only restoring")
    if (tuple(ds.influenced_dof.values) != body.enabled_dofs or
            tuple(ds.radiating_dof.values) != body.enabled_dofs or
            not np.array_equal(ds.omega.values, request.omegas) or
            not np.array_equal(ds.wave_direction.values, request.wave_directions)):
        raise ValueError("BEM grid or DOF ordering differs from the request")
    # The constant free-surface approximation acts at virtual G, the
    # rotation centre. This effective gravity contributes zero moment there.
    k = contract.chart_stiffness(source, BODY, ds.hydrostatic_stiffness.values)
    if coefficient_path is not None:
        with Path(coefficient_path).open("xb") as stream:
            np.savez(stream, periods=PERIODS, added_mass=ds.added_mass.values,
                     radiation_damping=ds.radiation_damping.values, stiffness=k,
                     excitation=ds.excitation_force.values[:,0], mass=m)
    if np.min(np.linalg.eigvalsh((k+k.T)[2:5,2:5]/2)) <= 0:
        raise ValueError("Unstable heave, roll or pitch restoring")
    responses = []
    for i, omega in enumerate(request.omegas):
        a, b = ds.added_mass.values[i], ds.radiation_damping.values[i]
        f = ds.excitation_force.values[i,0]
        q = continuous_reference(m, a, b, np.zeros_like(k), k, omega, f)
        z = k - omega**2*(m+a) - 1j*omega*b
        scale = np.linalg.norm(z)*np.linalg.norm(q)+np.linalg.norm(f)
        if not np.isfinite(q).all() or not np.linalg.norm(z@q-f) <= 1e-10*scale:
            raise ValueError("Invalid frequency response")
        responses.append(np.column_stack((q.real,q.imag)).tolist())
    from anyhydro.reciprocity import dataset_reciprocity
    return dict(inputs=spec, periods=PERIODS, dofs=DOFS, response=responses,
                spatial_mass_si=m.tolist(),
                coefficients=dict(added_mass=ds.added_mass.values.tolist(),
                                  radiation_damping=ds.radiation_damping.values.tolist(),
                                  stiffness=k.tolist(),
                                  excitation=np.stack((ds.excitation_force.values[:,0].real,
                                                       ds.excitation_force.values[:,0].imag), axis=-1).tolist()),
                reciprocity=dataset_reciprocity(ds), panels=count, mesh_profile=mesh,
                wet_panels=len(body.mesh.faces), lid_panels=len(body.lid_mesh.faces),
                mesh=body.mesh.mesh_hash, lid_mesh=body.lid_mesh.mesh_hash,
                dataset=hydro.dataset_content_hash(ds),
                centre=body.rotation_center, backend=ds.attrs["backend_version"],
                convention=ds.attrs["phasor_convention"], units="m/m, rad/m",
                status="unqualified training response")


def solve_batch(spec):
    """Sequential single-direction solves. Any failure discards the whole batch."""
    if type(spec) is not dict or "heading" in spec or "headings" not in spec:
        raise ValueError("Incomplete or unexpected BULKER batch settings")
    headings = parse_headings(spec["headings"])
    if (spec["headings"] != list(headings) or
            any(type(a) is not type(b) for a, b in zip(spec["headings"], headings))):
        raise ValueError("Headings are not in canonical form")
    runs = []
    for heading in headings:
        single = heading_spec(spec, heading)
        run = solve(single)
        if run["inputs"] != single:
            raise ValueError("Heading result does not match its request")
        runs.append(run)
    return dict(inputs=spec, headings=list(headings), runs=runs)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    inputs = json.loads((directory/"inputs.json").read_text(encoding="utf8"))
    result = solve_batch(inputs) if "headings" in inputs else solve(inputs)
    with (directory/"response.json").open("x", encoding="utf8") as out:
        json.dump(result, out, allow_nan=False, indent=2)
