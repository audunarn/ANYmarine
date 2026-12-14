"""Training BULKER single-heading frequency-domain development worker."""
import json
from math import cos, radians, tan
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


def panel_count(mesh):
    if type(mesh) is not str or mesh not in MESHES:
        raise ValueError("Unknown Training BULKER mesh")
    ends, middle, across, vertical, _ = MESHES[mesh]
    return 2*(2*ends+middle)*(across+vertical)


PANEL_COUNT = panel_count(DEFAULT_MESH)
GRAVITY = 9.81


def _mesh(hydro, panels, lid, interior):
    vertices, index, faces, sizes = [], {}, [], []
    for points in panels:
        poly = []
        for point in points:
            key = tuple(point)
            if key not in index:
                index[key] = len(vertices)
                vertices.append(point)
            if index[key] not in poly:
                poly.append(index[key])
        if len(poly) not in (3,4):
            raise ValueError("Degenerate BULKER panel")
        pts = np.array([vertices[i] for i in poly])
        normal = np.cross(pts[1]-pts[0], pts[2]-pts[0])
        direction = np.array([0.,0.,-1.]) if lid else pts.mean(axis=0)-interior
        if normal @ direction <= 0:
            raise ValueError("Invalid BULKER panel winding")
        sizes.append(len(poly))
        faces.append(poly+[-1]*(4-len(poly)))
    return hydro.HydroPanelMesh(vertices, faces, sizes, BODY, not lid,
                                ("training-bulker-prism-v1",), "")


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


def panel_body(study, pose, mesh=DEFAULT_MESH):
    """Construct the actual inclined waterline directly on the synthetic prism."""
    import anyhydro as hydro
    from anyhydro.hydrostatics_exact import immersed_volume_moments
    from anystability.reference.bulker import LENGTH, BEAM, TAPER, RHO

    g = study.total
    rotation, origin, centre, offset = body_frame(study, pose, LENGTH/2)
    a = -tan(pose.trim_rad)/cos(pose.heel_rad)
    b = -tan(pose.heel_rad)
    hull, lid = [], []
    count = panel_count(mesh)
    ends, middle, across, vertical, graded = MESHES[mesh]
    stations = [*np.linspace(0, TAPER, ends, endpoint=False),
                *np.linspace(TAPER, LENGTH-TAPER, middle, endpoint=False),
                *np.linspace(LENGTH-TAPER, LENGTH, ends+1)]
    # Cosine spacing concentrates panels at the chines and waterline.
    if graded:
        beam_nodes = -np.cos(np.linspace(0., np.pi, across+1))
        levels = (1-np.cos(np.linspace(0., np.pi, vertical+1)))/2
    sections = []
    for station in stations:
        x = station-LENGTH/2
        width = BEAM/2*min(1., station/TAPER, (LENGTH-station)/TAPER)
        section = np.empty((across+1,vertical+1,3))
        ys = width*beam_nodes if graded else np.linspace(-width, width, across+1)
        for j,y in enumerate(ys):
            height = pose.draft+a*x+b*y
            for k in range(vertical+1):
                z = height*levels[k] if graded else height*k/vertical
                section[j,k] = origin + rotation @ [x,y,z]
            section[j,vertical,2] = 0.
        sections.append(section)
    for left, right in zip(sections, sections[1:]):
        for i in range(across):
            for k, panels in ((0,hull), (vertical,lid)):
                panels.append((left[i,k], left[i+1,k], right[i+1,k], right[i,k]))
        for i in range(vertical):
            hull.append((left[0,i], right[0,i], right[0,i+1], left[0,i+1]))
            hull.append((left[-1,i], left[-1,i+1], right[-1,i+1], right[-1,i]))
    if len(hull)+len(lid) != count:
        raise ValueError("Unexpected hull and lid panel count")
    inside = origin + rotation @ [0.,0.,pose.draft/2]
    wet = _mesh(hydro, hull, False, inside)
    cap = _mesh(hydro, lid, True, inside)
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
    if type(heading) is not int or heading not in (0, 45, 90, 135, 180):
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
                mesh=body.mesh.mesh_hash, dataset=hydro.dataset_content_hash(ds),
                centre=body.rotation_center, backend=ds.attrs["backend_version"],
                convention=ds.attrs["phasor_convention"], units="m/m, rad/m",
                status="unqualified training response")


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    inputs = json.loads((directory/"inputs.json").read_text(encoding="utf8"))
    result = solve(inputs)
    with (directory/"response.json").open("x", encoding="utf8") as out:
        json.dump(result, out, allow_nan=False, indent=2)
