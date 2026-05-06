import numpy as np
from dataclasses import dataclass
from pxr import Usd, UsdGeom, Gf
from typing import List, Tuple, Dict, Any

from .constants import LIGHT_TYPES


#==============================================================================
#                             PARSING UTILS
#==============================================================================

def to_list(data):
    res = []
    if data is not None:
        res = [_ for _ in data]
    return res

# Recursively parse the prim tree to get all points, faceVertexCounts, and faceVertexIndices
# - points: Nx3
# - faceVertexCounts: 1xM, M is the number of faces
# - faceVertexIndices: sum(faceVertexCounts), points indices for each face
def recursive_parse(prim: Usd.Prim) -> Tuple[List[Gf.Vec3f], List[int], List[int]]:

    points_total = []
    faceVertexCounts_total = []
    faceVertexIndices_total = []

    if prim.IsA(UsdGeom.Mesh):
        prim_imageable = UsdGeom.Imageable(prim)
        xform_world_transform = np.array(
            prim_imageable.ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        )

        points = prim.GetAttribute("points").Get()
        faceVertexCounts = prim.GetAttribute("faceVertexCounts").Get()
        faceVertexIndices = prim.GetAttribute("faceVertexIndices").Get()
        faceVertexCounts = to_list(faceVertexCounts)
        faceVertexIndices = to_list(faceVertexIndices)
        points = to_list(points)
        points = np.array(points)  # Nx3
        ones = np.ones((points.shape[0], 1))  # Nx1
        points_h = np.hstack([points, ones])  # Nx4
        points_transformed_h = np.dot(points_h, xform_world_transform)  # Nx4
        points_transformed = points_transformed_h[:, :3] / points_transformed_h[:, 3][:, np.newaxis]  # Nx3
        points = points_transformed.tolist()
        points = np.array(points)

        if np.isnan(points).any():
            # There is "nan" in points
            print("[GRGenerator: Recursive Parse] Found NaN in points, performing clean-up...")
            nan_mask = np.isnan(points).any(axis=1)  
            valid_points_mask = ~nan_mask  
            points_clean = points[valid_points_mask].tolist()
            faceVertexIndices = np.array(faceVertexIndices).reshape(-1, 3)
            old_to_new_indices = np.full(points.shape[0], -1)
            old_to_new_indices[valid_points_mask] = np.arange(np.sum(valid_points_mask))
            valid_faces_mask = np.all(old_to_new_indices[faceVertexIndices] != -1, axis=1)
            faceVertexIndices_clean = old_to_new_indices[faceVertexIndices[valid_faces_mask]].flatten().tolist()
            faceVertexCounts_clean = np.array(faceVertexCounts)[valid_faces_mask].tolist()
            base_num = len(points_total)
            faceVertexIndices_total.extend((base_num + np.array(faceVertexIndices_clean)).tolist())
            faceVertexCounts_total.extend(faceVertexCounts_clean)
            points_total.extend(points_clean)
        else:
            base_num = len(points_total)
            faceVertexIndices = np.array(faceVertexIndices)
            faceVertexIndices_total.extend((base_num + faceVertexIndices).tolist())
            faceVertexCounts_total.extend(faceVertexCounts)
            points_total.extend(points)

    children = prim.GetChildren()
    for child in children:
        child_points, child_faceVertexCounts, child_faceVertexIndices = recursive_parse(child)
        base_num = len(points_total)
        child_faceVertexIndices = np.array(child_faceVertexIndices)
        faceVertexIndices_total.extend((base_num + child_faceVertexIndices).tolist())
        faceVertexCounts_total.extend(child_faceVertexCounts)
        points_total.extend(child_points)

    return (
        points_total,
        faceVertexCounts_total,
        faceVertexIndices_total,
    )


@dataclass
class PrimMeshData:
    """Per-prim mesh data extracted from USD, preserving object identity."""
    prim_path: str           # "/World/Table/Leg01"
    prim_name: str           # "Leg01" (leaf name = object identity)
    vertices: np.ndarray     # (V, 3) world-space positions
    face_vertex_counts: list # original N-gon counts
    face_vertex_indices: list # flat vertex index list


def recursive_parse_per_prim(prim: Usd.Prim, prefilter_set=None) -> List[PrimMeshData]:
    """Walk the prim tree and return one PrimMeshData per Mesh prim.

    Unlike recursive_parse() which merges everything, this preserves
    per-prim identity so callers can assign per-object face IDs.

    Args:
        prim: USD prim to start traversal from.
        prefilter_set: Optional Set[str] of prim paths to keep.
                       If provided, skip Mesh prims whose path is not in this set.
    """
    results = []

    if prim.IsA(UsdGeom.Mesh):
        # Pre-filter: if set is provided and this prim is not in it, skip mesh loading
        if prefilter_set is not None and str(prim.GetPath()) not in prefilter_set:
            for child in prim.GetChildren():
                results.extend(recursive_parse_per_prim(child, prefilter_set))
            return results
        prim_imageable = UsdGeom.Imageable(prim)
        xform = np.array(
            prim_imageable.ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        )

        points = prim.GetAttribute("points").Get()
        fvc = prim.GetAttribute("faceVertexCounts").Get()
        fvi = prim.GetAttribute("faceVertexIndices").Get()

        fvc = to_list(fvc)
        fvi = to_list(fvi)
        points = np.array(to_list(points))  # (V, 3)

        # Skip mesh prims with no authored points
        if points.size == 0:
            for child in prim.GetChildren():
                results.extend(recursive_parse_per_prim(child, prefilter_set))
            return results

        # Apply world transform
        ones = np.ones((points.shape[0], 1))
        pts_h = np.dot(np.hstack([points, ones]), xform)
        pts = pts_h[:, :3] / pts_h[:, 3:4]

        # NaN cleanup using faceVertexCounts (not .reshape(-1,3) which assumes tris)
        if np.isnan(pts).any():
            print(f"[usd_utils] NaN in {prim.GetPath()}, cleaning up...")
            valid_mask = ~np.isnan(pts).any(axis=1)
            old_to_new = np.full(pts.shape[0], -1, dtype=int)
            old_to_new[valid_mask] = np.arange(int(valid_mask.sum()))

            clean_pts = pts[valid_mask]
            clean_fvc = []
            clean_fvi = []
            idx = 0
            for count in fvc:
                face_indices = fvi[idx:idx + count]
                remapped = [old_to_new[i] for i in face_indices]
                if all(r != -1 for r in remapped):
                    clean_fvc.append(count)
                    clean_fvi.extend(remapped)
                idx += count
            pts = clean_pts
            fvc = clean_fvc
            fvi = clean_fvi

        results.append(PrimMeshData(
            prim_path=str(prim.GetPath()),
            prim_name=prim.GetName(),
            vertices=pts,
            face_vertex_counts=fvc,
            face_vertex_indices=fvi,
        ))

    for child in prim.GetChildren():
        results.extend(recursive_parse_per_prim(child, prefilter_set))

    return results


#==============================================================================
#                             CHECK UTILS
#==============================================================================

# Check if a Xform type prim is empty, 
# the empty xform is generated because the connector does not support exporting this type of object.
def IsEmptyXform(xform_prim):
    assert xform_prim.IsA(UsdGeom.Xform)
    return len(xform_prim.GetChildren()) == 0

# Check if a Xform type prim is a mesh, because the scenes may exist xforms composed entirely of lights.
# The Xform type may be structured as follows:
# - All elements are lights,            e.g. a complex lighting group.
# - All elements are meshes,            e.g. a tabel with a tabletop and its legs.
# - Consists of both lights and meshes, e.g. a cabinet with structure and its display light.
def IsMeshXform(prim):
    if prim.IsA(UsdGeom.Mesh):
        return True
    children = prim.GetChildren()
    for child in children:
        if IsMeshXform(child):
            return True
    return False


#==============================================================================
#                             COMPUTE UTILS
#==============================================================================
def compute_bbox(prim: Usd.Prim) -> np.ndarray:
    """
    Compute Bounding Box using ComputeWorldBound at UsdGeom.Imageable

    Args:
        prim: A prim to compute the bounding box.

    Returns: 
        bound_range: A numpy array, [(min_x, min_y, min_z), (max_x, max_y, max_z)]
    """
    imageable: UsdGeom.Imageable = UsdGeom.Imageable(prim)
    time = Usd.TimeCode.Default()
    bound = imageable.ComputeWorldBound(time, UsdGeom.Tokens.default_)
    bound_range = bound.ComputeAlignedBox()
    bbox_min = bound_range.min
    bbox_max = bound_range.max
    bound_range = np.array([bbox_min, bbox_max])
    return bound_range
            
#==============================================================================
#                              ATTRIBUTE UTILS
#==============================================================================
def visiblePrims(prim: Usd.Prim) -> None:
    for child in prim.GetChildren():
        UsdGeom.Imageable(child).MakeVisible()
        visiblePrims(child)
    return

def print_prim_attributes(prim: Usd.Prim, indent: int = 0) -> None:
    prefix = "  " * indent
    print(f"{prefix}Prim: {prim.GetPath()} (Type: {prim.GetTypeName()})")
    
    attributes = prim.GetAttributes()
    for attribute in attributes:
        attribute_name = attribute.GetName()
        print(f"{prefix}  - {attribute_name}")
    
    children = prim.GetChildren()
    for child in children:
        print_prim_attributes(child, indent + 1)


def set_prim_cast_shadow_true(prim: Usd.Prim) -> None:

    if prim.IsA(UsdGeom.Mesh) or prim.IsA(UsdGeom.Xform):
        attributes = prim.GetAttributes()
        for attribute in attributes:
            attribute_name = attribute.GetName()
            if attribute_name == "primvars:doNotCastShadows":
                # print(f"[GRGenerator: Set Cast Shadow] Prim {prim.GetPath()} is setted with castShadow True. \
                #         Previously: {not attribute.Get()}")
                attribute.Set(False)
                return

        children = prim.GetChildren()
        for child in children:
            set_prim_cast_shadow_true(child)



def get_all_light_prims(stage: Usd.Stage) -> List[Usd.Prim]:
    """Get all light prims in the stage."""
    light_prims = []
    for prim in stage.Traverse():
        if prim.GetTypeName() in LIGHT_TYPES:
            light_prims.append(prim)
    return light_prims

def randomize_single_light_attributes(light_prim: Usd.Prim) -> Dict[str, Any]:
    """Randomize attributes of a single light prim.
    
    Returns:
        dict: Dictionary containing the randomized parameters
    """
    
    scale_rand = np.random.uniform(0.5, 1.5)
    color_temp = np.random.normal(4500, 1500)
    intensity = np.random.normal(25000, 5000)
    color = (np.random.uniform(0.1, 0.9), np.random.uniform(0.1, 0.9), np.random.uniform(0.1, 0.9))
    
    light_prim.GetAttribute("xformOp:scale").Set((scale_rand, scale_rand, scale_rand))
    light_prim.GetAttribute("inputs:colorTemperature").Set(color_temp)
    light_prim.GetAttribute("inputs:enableColorTemperature").Set(True)
    light_prim.GetAttribute("inputs:intensity").Set(intensity)
    light_prim.GetAttribute("inputs:color").Set(color)
    
    return {
        "scale": scale_rand,
        "colorTemperature": color_temp,
        "intensity": intensity,
        "color": color
    }



def randomize_all_light_attributes(stage: Usd.Stage) -> Dict[str, Any]:
    """Randomize attributes of all light prims in the stage."""
    light_prims = get_all_light_prims(stage)
    randomized_params = {}
    for light_prim in light_prims:
        params = randomize_single_light_attributes(light_prim)
        randomized_params[str(light_prim.GetPath())] = params
    return randomized_params


def apply_light_attributes(stage: Usd.Stage, light_params: Dict[str, Any]) -> None:
    """Apply saved light parameters to all light prims in the stage.
    
    Args:
        stage: USD stage containing light prims
        light_params: Dictionary mapping light prim paths to their parameters
                     Format: {"/path/to/light": {"scale": ..., "colorTemperature": ..., ...}}
    """
    for light_path_str, params in light_params.items():
        light_prim = stage.GetPrimAtPath(light_path_str)
        if light_prim.IsValid():
            scale = params["scale"]
            light_prim.GetAttribute("xformOp:scale").Set((scale, scale, scale))
            light_prim.GetAttribute("inputs:colorTemperature").Set(params["colorTemperature"])
            light_prim.GetAttribute("inputs:enableColorTemperature").Set(True)
            light_prim.GetAttribute("inputs:intensity").Set(params["intensity"])
            light_prim.GetAttribute("inputs:color").Set(tuple(params["color"]))
        else:
            print(f"[Warning] Light prim not found: {light_path_str}")


if __name__ == "__main__":
    test_path = "/path/to/your/scene.usd"
    stage = Usd.Stage.Open(test_path)
    randomize_all_light_attributes(stage)

