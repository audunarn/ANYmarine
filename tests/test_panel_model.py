"""Neutral panel algorithms. No Qt, no solver."""
from dataclasses import dataclass
import json

import numpy as np
import pytest

pytest.importorskip("anymesher.panel_inspection")
pytest.importorskip("anyfileio.panel_mesh")

from anymarine import panel_model as pm

A, B, C, D = (0, 0, -1), (0, 1, -1), (1, 1, -1), (1, 0, -1)
E, F = (0, 0, 0), (1, 0, 0)


@dataclass
class Mesh:
    vertices: np.ndarray
    faces: np.ndarray
    face_sizes: np.ndarray
    mesh_hash: str = "abc"
    outward_normals_verified: bool = True


def mesh(*panels, **kw):
    index, vertices, faces = {}, [], []
    for panel in panels:
        row = []
        for point in panel:
            if point not in index:
                index[point] = len(vertices)
                vertices.append(point)
            row.append(index[point])
        faces.append(row + [-1]*(4-len(row)))
    return Mesh(np.array(vertices, float), np.array(faces), np.array([len(p) for p in panels]), **kw)


HULL = mesh((A, B, C, D), (E, A, D, F), (E, A, B))


def test_geometry_and_quality():
    p = pm.panel_arrays(HULL)
    g = pm.panel_geometry(p)
    np.testing.assert_allclose(g.areas, [1, 1, .5])
    np.testing.assert_allclose(g.normals[0], [0, 0, -1])
    np.testing.assert_allclose(g.normals[1], [0, -1, 0])
    np.testing.assert_allclose(g.edge_ratio, [1, 1, 2**.5])
    assert not g.degenerate.any() and g.warp.max() == 0
    q = pm.quality(p, g)
    assert (q["panels"], q["quads"], q["triangles"], q["degenerate"]) == (3, 2, 1, 0)
    assert q["area"]["total"] == pytest.approx(2.5)
    assert (q["unique_edges"], q["free_edges"], q["nonmanifold_edges"]) == (8, 5, 0)
    assert q["mesh_hash"] == "abc" and len(q["content_hash"]) == 64
    assert "Mesh hash abc" in pm.format_quality("Hull", q)
    assert "Normal (0.0000, 0.0000, -1.0000)" in pm.format_details("Hull", pm.panel_details(p, g, 0))


def test_edges_are_real_boundaries_without_diagonals():
    p = pm.panel_arrays(mesh((A, B, C, D)))
    assert len(pm.boundary_edges(p)) == 4
    assert {tuple(e) for e in pm.boundary_edges(p)} == {(0, 1), (1, 2), (2, 3), (0, 3)}
    triangles, owner = pm.triangulate(p)
    assert len(triangles) == 2 and owner.tolist() == [0, 0]


def test_degenerate_and_warped_panels_are_flagged():
    flat = (0, 0, 0), (1, 0, 0), (2, 0, 0), (1, 0, 0)
    sliver = pm.panel_geometry(pm.panel_arrays(mesh(flat)))
    assert sliver.degenerate.all()
    warped = pm.panel_geometry(pm.panel_arrays(mesh(((0, 0, 0), (1, 0, 0), (1, 1, .5), (0, 1, 0)))))
    assert warped.warp[0] > .1 and not warped.degenerate[0]
    dup = Mesh(np.eye(3), np.array([[0, 1, 1, -1]]), np.array([3]))
    assert pm.panel_geometry(pm.panel_arrays(dup)).degenerate[0]


@pytest.mark.parametrize("faces,sizes", [([[0, 1, 9, -1]], [3]), ([[0, 1, -1, -1]], [3]),
                                         ([[0, 1, 2, 2]], [3]), ([[0, 1, 2, -1]], [2])])
def test_invalid_meshes_are_refused(faces, sizes):
    with pytest.raises(ValueError):
        pm.panel_arrays(Mesh(np.eye(3), np.array(faces), np.array(sizes)))
    with pytest.raises(ValueError):
        pm.panel_arrays(Mesh(np.full((3, 3), np.nan), np.array([[0, 1, 2, -1]]), np.array([3])))


def test_normal_needles_follow_normals():
    p = pm.panel_arrays(mesh((A, B, C, D)))
    positions, triangles = pm.normal_needles(p, pm.panel_geometry(p))
    assert triangles.shape == (1, 3)
    assert positions[2][2] < -1 and positions[2][:2].tolist() == pytest.approx([.5, .5])


def test_gdf_is_wet_only_full_ulen1_with_repeated_triangle_vertex():
    text = pm.gdf_text(pm.panel_arrays(HULL))
    lines = text.splitlines()
    assert lines[1].split()[:2] == ["1.0", "9.80665"] and lines[2].split()[:2] == ["0", "0"]
    assert lines[3].split()[0] == "3" and len(lines) == 7
    numbers = [list(map(float, row.split())) for row in lines[4:]]
    assert all(len(row) == 12 for row in numbers)
    assert numbers[2][6:9] == numbers[2][9:12] == [0., 1., -1.]
    assert numbers[0][:3] == [0., 0., -1.]
    with pytest.raises(ValueError):
        pm.gdf_text(pm.panel_arrays(Mesh(np.zeros((0, 3)), np.zeros((0, 4)), np.zeros(0))))


def test_gdf_refuses_degenerate_and_polygons():
    flat = mesh(((0, 0, 0), (1, 0, 0), (2, 0, 0), (1, 0, 0)))
    with pytest.raises(ValueError, match="degenerate"):
        pm.gdf_text(pm.panel_arrays(flat))
    pent = Mesh(np.array([[0, 0, 0], [1, 0, 0], [2, 1, 0], [1, 2, 0], [0, 1, 0]], float),
                np.array([[0, 1, 2, 3, 4]]), np.array([5]))
    with pytest.raises(ValueError, match="triangles and quad"):
        pm.gdf_text(pm.panel_arrays(pent))


def test_data_export_has_both_meshes_and_no_overwrite(tmp_path):
    lid = mesh(((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)), mesh_hash="lidhash", outward_normals_verified=False)
    data = json.loads(pm.data_text(pm.panel_arrays(HULL), pm.panel_arrays(lid)))
    assert data["format"] == pm.FORMAT and data["units"]["length"] == "m"
    assert data["hull"]["mesh_hash"] == "abc" and data["lid"]["mesh_hash"] == "lidhash"
    assert data["hull"]["faces"][2] == [4, 0, 1]
    assert data["hull"]["panel_ids"] == [1, 2, 3] and len(data["lid"]["normals"]) == 1
    assert data["lid"]["outward_normals_verified"] is False
    assert json.loads(pm.data_text(pm.panel_arrays(HULL)))["lid"] is None
    path = tmp_path/"a.json"
    pm.write_new(path, "x")
    with pytest.raises(FileExistsError):
        pm.write_new(path, "y")
    assert path.read_text() == "x"
