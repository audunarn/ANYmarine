"""Presentation and export of ANYmesher inspection data."""
from anymesher.panel_inspection import (
    boundary_edges, content_hash, inspection_record, normal_needles, panel_arrays,
    panel_details, panel_geometry, quality, triangulate,
)


def __getattr__(name):
    """Keep the export API available without requiring file writers to view panels."""
    if name in ("FORMAT", "write_new"):
        from anyfileio import panel_mesh
        return getattr(panel_mesh, name)
    raise AttributeError(name)


__all__ = ["boundary_edges", "normal_needles", "panel_arrays", "panel_details",
           "panel_geometry", "quality", "triangulate", "FORMAT", "write_new",
           "format_details", "format_quality", "gdf_text", "data_text"]


def _n(value, spec=".4g"):
    return "-" if value is None else format(value, spec)


def format_details(role, d, units="m"):
    v = lambda row: "(" + ", ".join(format(x, ".4f") for x in row) + ")"
    lines = [f"{role} panel {d['id']} · {d['sides']} sides" + (" · DEGENERATE" if d["degenerate"] else ""),
             f"Area {_n(d['area'])} {units}²",
             f"Edges {', '.join(format(e, '.4g') for e in d['edge_lengths'])} {units}",
             f"Edge ratio {_n(d['edge_ratio'])} · warp {_n(d['warp'], '.3g')}",
             f"Centre {v(d['centroid'])}", f"Normal {v(d['normal'])}"]
    lines += [f"v{vid}  {v(pt)}" for vid, pt in zip(d["vertex_ids"], d["vertices"])]
    return "\n".join(lines)


def format_quality(role, q, units="m"):
    area, edge, ratio = q["area"], q["edge_length"], q["edge_ratio"]
    verified = {True: "yes", False: "no", None: "not stated"}[q["outward_normals_verified"]]
    return "\n".join([
        f"{role}: {q['panels']} panels ({q['quads']} quad, {q['triangles']} tri"
        + (f", {q['other']} other" if q["other"] else "") + f") · {q['vertices']} vertices",
        f"Area {units}²  min {_n(area['min'])}  mean {_n(area['mean'])}  max {_n(area['max'])}"
        f"  total {_n(area['total'])}",
        f"Edge {units}  min {_n(q['shortest_edge']['min'])}  mean {_n(edge['mean'])}"
        f"  max {_n(q['longest_edge']['max'])}",
        f"Edge ratio  min {_n(ratio['min'])}  mean {_n(ratio['mean'])}  max {_n(ratio['max'])}",
        f"Max warp {_n(q['warp_max'], '.3g')} · degenerate {q['degenerate']}",
        f"Edges {q['unique_edges']}: free {q['free_edges']}, shared {q['shared_edges']},"
        f" over-shared {q['nonmanifold_edges']} · unused vertices {q['unused_vertices']}",
        f"Outward normals verified by source: {verified}",
        f"Mesh hash {q['mesh_hash'] or 'not supplied'}",
        f"Content hash {q['content_hash'][:32]}"])


def gdf_text(hull, *, title=""):
    from anyfileio.panel_mesh import gdf_text as serialize
    geometry = panel_geometry(hull)
    if geometry.degenerate.any():
        raise ValueError(f"{int(geometry.degenerate.sum())} degenerate panels, nothing exported")
    label = f"ANYmarine wet hull, no lid. {title} {hull.mesh_hash or content_hash(hull)[:32]}"
    return serialize(hull, title=label)


def data_text(hull, lid=None, *, units="m"):
    from anyfileio.panel_mesh import data_text as serialize
    return serialize(inspection_record(hull, "hull"),
                     None if lid is None else inspection_record(lid, "lid"), units=units)


def project_surfaces(project, body, sheet=None):
    """Use the same neutral-frame binding as the hydro import."""
    from .hydro import expected_world_lid, expected_world_mesh
    from .surface_assignments import panel_mesh

    hull = expected_world_mesh(body)
    if sheet is not None:
        return panel_mesh(sheet.mesh, sheet.semantics, body.reference_position), None
    lid = None if body.hydro_lid is None else expected_world_lid(body, project.equilibrium.waterline_z)
    return hull, lid


def refinement_blocker(project, body):
    if body.hydro_lid_policy != "free_surface_v1":
        return "The numerical lid uses a fixed mesh policy."
    if (body.hydro_sidecar or body.hydro_surfaces or project.hydro_provenance is not None
            or project.linear_inputs is not None or project.native_inputs is not None
            or project.line_equilibrium_inputs is not None or project.equilibrium_adoption is not None):
        return "Bound analysis inputs or surface assignments require regeneration at their source."
    return ""


def refine_body(project, body):
    """Stage an immutable project edit, retaining results and their producing snapshots."""
    from anymesher.marine_panels import refine_triangles
    from .domain import BodyMesh
    from .bulker_rao import MAX_PANELS

    if not any(item is body for item in project.bodies):
        raise ValueError("Body no longer belongs to this project")
    reason = refinement_blocker(project, body)
    if reason:
        raise ValueError(reason)
    count = sum(len(mesh.triangles) for mesh in (body.mesh, body.hydro_lid) if mesh is not None)
    if 4*count > MAX_PANELS:
        raise ValueError(f"Refinement needs {4*count:,} panels, above the {MAX_PANELS:,} limit")

    def refine(mesh):
        if mesh is None:
            return None
        v, f = refine_triangles(mesh.positions, mesh.triangles, max_panels=MAX_PANELS)
        return BodyMesh(v.tolist(), f.tolist())

    project_surfaces(project, body)
    candidate = body.with_edits(mesh=refine(body.mesh), hydro_lid=refine(body.hydro_lid))
    project_surfaces(project, candidate)
    return project.with_edits(bodies=tuple(candidate if b is body else b for b in project.bodies))
