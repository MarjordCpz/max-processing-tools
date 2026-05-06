import numpy as np
import open3d as o3d
from .prim_utils import recursive_parse
from .stage_utils import get_all_mesh_prims, remove_empty_xform

def get_mesh_from_points_and_faces(points, faceVertexCounts, faceVertexIndices):
    mesh = o3d.geometry.TriangleMesh()
    mesh.vertices = o3d.utility.Vector3dVector(points)
    triangles = []
    idx = 0
    for count in faceVertexCounts:
        if count == 3:
            triangles.append(faceVertexIndices[idx : idx + 3])
        idx += count
    mesh.triangles = o3d.utility.Vector3iVector(triangles)
    mesh.compute_vertex_normals()
    return mesh

def sample_points_from_mesh(mesh, num_points=1000):
    pcd = mesh.sample_points_uniformly(number_of_points=num_points)
    return pcd

def sample_points_from_prim(prim, num_points=1000):
    points, faceVertexCounts, faceVertexIndices = recursive_parse(prim)
    mesh = get_mesh_from_points_and_faces(points, faceVertexCounts, faceVertexIndices)
    pcd = sample_points_from_mesh(mesh, num_points)
    return np.asarray(pcd.points), mesh

def usd2pcd(stage):
    meters_per_unit = stage.GetMetadata('metersPerUnit')
    stage_wo_empty_xform = remove_empty_xform(stage)
    mesh_prims = get_all_mesh_prims(stage_wo_empty_xform)
    pcs_all = []
    sample_points_number = 100000
    for prim in mesh_prims:
        pcs, mesh = sample_points_from_prim(prim, sample_points_number)
        pcs_all.append(pcs)
    pcs_all = np.concatenate(pcs_all, axis=0) * meters_per_unit
    scene_pcd = o3d.geometry.PointCloud()
    scene_pcd.points = o3d.utility.Vector3dVector(pcs_all)
    scene_pcd.colors = o3d.utility.Vector3dVector(np.ones_like(pcs_all)*0.4)
    scene_pcd = scene_pcd.voxel_down_sample(0.05)
    return scene_pcd