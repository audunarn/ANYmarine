"""Display geometry derived from the teaching study, separate from BEM panels."""
import numpy as np

from .bulker_rao import GRAVITY, body_frame


def prism(outline, bottom, top):
    """Extrude a convex plan in hull coordinates with outward triangle winding."""
    ring = np.asarray(outline, float)
    x, y = ring.T
    if np.dot(x, np.roll(y, -1)) < np.dot(y, np.roll(x, -1)):
        ring = ring[::-1]
    n = len(ring)
    points = np.column_stack((np.tile(ring, (2, 1)), np.repeat([bottom, top], n)))
    faces = []
    for i in range(n):
        j = (i+1) % n
        faces.extend(((i, j, j+n), (i, j+n, i+n)))
    for i in range(1, n-1):
        faces.extend(((0, i+1, i), (n, n+i, n+i+1)))
    return points, np.asarray(faces, dtype=np.uint32)


def loading_parts(study, pose):
    geometry = study.arrangement
    xs, heights = zip(*geometry.profile)
    mid = (min(xs)+max(xs))/2
    rotation, origin = np.eye(3), np.zeros(3)
    if pose is not None:
        rotation, origin, _, _ = body_frame(study, pose, mid)

    def world(points):
        return (points-[mid, 0., 0.]) @ rotation.T + origin

    points, triangles = prism(geometry.plan, min(heights), max(heights))
    yield "hull", "Hull", world(points), triangles
    for kind, boxes in (("cargo", geometry.cargo), ("ballast", geometry.ballast)):
        for box in boxes:
            load = box.load
            dx, dy = box.length/2, box.width/2
            outline = [(load.x+i*dx, load.y+j*dy) for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))]
            bottom = load.z-box.filled_height/2
            points, triangles = prism(outline, bottom, bottom+box.height)
            yield "envelope", load.name, world(points), triangles
            if box.filled_height > 0:
                points, triangles = prism(outline, bottom, bottom+box.filled_height)
                yield kind, load.name, world(points), triangles
    # Symbols only. Service-group dimensions are unknown.
    size = (max(xs)-min(xs))/150
    ring = size*np.array([[1,0,0],[0,1,0],[-1,0,0],[0,-1,0],[0,0,1],[0,0,-1]])
    faces = np.array([(i,(i+1)%4,4) for i in range(4)]+
                     [((i+1)%4,i,5) for i in range(4)], dtype=np.uint32)
    for w in (*study.fixed, study.total):
        yield "cg" if w is study.total else "fixed", w.name, world(ring+[w.x,w.y,w.z]), faces


def water_grid(length, period, heading):
    """Unit-amplitude incident field, exp(-iωt), in the hydro solver frame."""
    x, y = np.meshgrid(np.linspace(-.82*length, .82*length, 49),
                       np.linspace(-.42*length, .42*length, 25))
    v = np.column_stack((x.ravel(), y.ravel(), np.zeros(x.size)))
    i = np.arange(x.size).reshape(x.shape)[:-1,:-1].ravel()
    j = i+x.shape[1]
    faces = np.vstack((np.column_stack((i,i+1,j)), np.column_stack((j,i+1,j+1))))
    beta = np.radians(heading)
    k = (2*np.pi/period)**2/GRAVITY
    phase = k*(v[:,0]*np.cos(beta)+v[:,1]*np.sin(beta))
    return v, faces.astype(np.uint32), phase


def motion_frame(response, centre, phase, *, amplitude=1.):
    """Scale global DOFs by incident amplitude in metres before rotating about virtual G."""
    from .reference_comparison import pose, rigid_motion
    translation, rotation = pose(response, amplitude=amplitude, omega=1., time=phase)
    transform = rigid_motion(translation, rotation)
    transform[:3, 3] += centre - transform[:3, :3] @ centre
    return transform, np.array(translation + rotation)
