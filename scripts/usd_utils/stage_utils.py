from pxr import Usd, UsdGeom
from typing import List
from .prim_utils import IsEmptyXform, IsMeshXform
from .prim_utils import set_prim_cast_shadow_true
from .constants import LIGHT_TYPES


# Get all mesh prims in the stage, including those inside Xform type prims.
def get_all_mesh_prims(stage, node_path="/World"):
    world_prim = stage.GetPrimAtPath(node_path)
    mesh_prims = []
    for prim in world_prim.GetAllChildren():
        if prim.IsA(UsdGeom.Mesh):
            mesh_prims.append(prim)
        if prim.IsA(UsdGeom.Xform) and not IsEmptyXform(prim) and IsMeshXform(prim):
            mesh_prims.append(prim)
    return mesh_prims

# Get all mesh prims in the scope.
# Handles both nested scopes (Instances/Instance_0/mesh) and flat scopes (Noise/mesh).
def get_all_mesh_prims_from_scope(stage, scope_name="Instances"):
    all_mesh_list = []
    scope_prim = stage.GetPrimAtPath(f"/World/{scope_name}")
    if not scope_prim or not scope_prim.IsValid():
        return all_mesh_list
    for child in scope_prim.GetChildren():
        # Direct mesh child (flat scope like Noise, Uncategorized, Structure)
        if child.IsA(UsdGeom.Mesh):
            all_mesh_list.append(child)
        elif child.IsA(UsdGeom.Xform) and not IsEmptyXform(child):
            if IsMeshXform(child):
                # Xform wrapping a single mesh (flat scope)
                all_mesh_list.append(child)
            # Also recurse into sub-scope (nested scope like Instances/Instance_0/)
            nested = get_all_mesh_prims(stage, f"/World/{scope_name}/{child.GetName()}")
            all_mesh_list.extend(nested)
    return all_mesh_list

def get_first_prims_from_scope(stage, scope_name="Instances"):
    first_prim_list = []
    scope = stage.GetPrimAtPath(f"/World/{scope_name}")
    for prim in scope.GetChildren():
        first_prim_list.append(prim)
    return first_prim_list

# Remove all empty Xform type prims in the stage.
def remove_empty_xform(stage):
    all_xforms = [prim for prim in stage.Traverse() if prim.IsA(UsdGeom.Xform) and prim.GetPath()!= "/World"]
    all_xforms.sort(key=lambda x: len(x.GetPath().pathString.split("/")), reverse=True)
    for prim in all_xforms:
        if IsEmptyXform(prim): stage.RemovePrim(prim.GetPath())
    return stage

# Maybe all prims are contained in the whole scene, present as a single root xform
def strip_world_prim(stage):
    scene_root = stage.GetPrimAtPath("/World")
    mesh_prims = get_all_mesh_prims(stage)
    if len(mesh_prims) == 1:
        scene_root = mesh_prims[0]
    return scene_root

# Turn on all lighting in the stage.
def switch_all_lights(stage, action="on"):
    action_list = ["on", "off"]
    assert action in action_list, f"Invalid action {action}, should be one of {action_list}"

    for prim in stage.Traverse():
        if prim.GetTypeName() in LIGHT_TYPES:
            if action == "on":
                UsdGeom.Imageable(prim).MakeVisible()
            else:
                UsdGeom.Imageable(prim).MakeInvisible()

def remove_original_cameras(stage):
    camera_list = get_first_prims_from_scope(stage)
    for camera_prim in camera_list:
        stage.RemovePrim(camera_prim.GetPath())

def setup_all_prims_cast_shadow_true_in_copy_stage(stage: Usd.Stage) -> None:
    all_mesh_prims = []
    for scope_name in ["scene/Instances", "scene/Structure", "scene/Noise", "scene/Uncategorized"]:
        scope_prim = stage.GetPrimAtPath(f"/World/{scope_name}")
        if scope_prim and scope_prim.IsValid():
            all_mesh_prims.extend(get_all_mesh_prims_from_scope(stage, scope_name=scope_name))
    for prim in all_mesh_prims:
        print(f"[DEBUG] Setting prim {prim.GetName()} at {prim.GetPath()} cast shadow true.")
        set_prim_cast_shadow_true(prim)

# Hardcode the general cast shadow true for all prims in the stage.
def setup_all_prims_cast_shadow_true(stage: Usd.Stage) -> None:
    for prim in stage.Traverse():
        set_prim_cast_shadow_true(prim)
