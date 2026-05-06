"""
split_and_merge.py - Organize USD scene using annotation results.

Reads annotation data from a segmentation directory and reorganizes the USD
scene into a structured hierarchy:

  /World/
    /scene/
      /Instances/          ← objects with SII, semantic=NONE
      /Structure/          ← structural prims (Ceiling_0, Wall_1, ...)
      /Noise/              ← noise prims (original names)
      /Uncategorized/      ← SII=-1, semantic=NONE
    /Lights/
    /Cameras/

Usage:
  python -m scripts.usd_utils.split_and_merge --usd_path scene.usd --seg_dir seg/
"""

import argparse
import os
import shutil
import h5py
import numpy as np
import pandas as pd
from pxr import Usd, UsdGeom

try:
    from .constants import LIGHT_TYPES
except ImportError:
    from constants import LIGHT_TYPES

# Semantic class constants (matching scene_annotation_tool)
SEMANTIC_NONE = -1
SEMANTIC_NOISE = 0
SEMANTIC_CEILING = 1
SEMANTIC_FLOOR = 2
SEMANTIC_WALL = 3
SEMANTIC_BACKGROUND = 4

SEMANTIC_CLASS_NAMES = {
    SEMANTIC_NOISE: "Noise",
    SEMANTIC_CEILING: "Ceiling",
    SEMANTIC_FLOOR: "Floor",
    SEMANTIC_WALL: "Wall",
    SEMANTIC_BACKGROUND: "Background",
}

STRUCTURAL_CLASSES = {SEMANTIC_CEILING, SEMANTIC_FLOOR, SEMANTIC_WALL, SEMANTIC_BACKGROUND}


def move_prim(source_path, target_path, editor):
    """Move USD prim to new location."""
    editor.MovePrimAtPath(source_path, target_path)
    editor.ApplyEdits()


def load_annotation_data(seg_dir):
    """Load object-level annotation data from a segmentation directory.

    Reads three files:
      - metadata_objects.csv   → object_name list (row index = object index)
      - mesh_objects_sii.hdf5  → one SII per object (same index)
      - mesh_objects_semantic.hdf5 → one semantic class per object (same index)

    Returns:
        dict[str, tuple[int, int]]: {object_name: (sii, semantic_class)}
    """
    csv_path = os.path.join(seg_dir, "metadata_objects.csv")
    sii_path = os.path.join(seg_dir, "mesh_objects_sii.hdf5")
    semantic_path = os.path.join(seg_dir, "mesh_objects_semantic.hdf5")

    # Read object names
    df = pd.read_csv(csv_path)
    object_names = df["object_name"].tolist()
    n_objects = len(object_names)

    # Read SII (object-level)
    with h5py.File(sii_path, "r") as f:
        sii_array = f["dataset"][:].flatten().astype(int)
    assert len(sii_array) == n_objects, (
        f"SII array length {len(sii_array)} != object count {n_objects}"
    )

    # Read semantic class (backward compatible: fill -1 if file missing)
    if os.path.exists(semantic_path):
        with h5py.File(semantic_path, "r") as f:
            semantic_array = f["dataset"][:].flatten().astype(int)
        assert len(semantic_array) == n_objects, (
            f"Semantic array length {len(semantic_array)} != object count {n_objects}"
        )
    else:
        print(f"[WARN] {semantic_path} not found, treating all as SEMANTIC_NONE")
        semantic_array = np.full(n_objects, SEMANTIC_NONE, dtype=int)

    # Build mapping
    annotation = {}
    for i, name in enumerate(object_names):
        annotation[name] = (int(sii_array[i]), int(semantic_array[i]))

    print(f"[SPLIT_MERGE] Loaded {n_objects} objects from {seg_dir}")
    # Summary stats
    n_noise = sum(1 for _, (_, s) in annotation.items() if s == SEMANTIC_NOISE)
    n_struct = sum(1 for _, (_, s) in annotation.items() if s in STRUCTURAL_CLASSES)
    n_instance = sum(1 for _, (sii, s) in annotation.items() if sii >= 0 and s == SEMANTIC_NONE)
    n_uncat = sum(1 for _, (sii, s) in annotation.items() if sii < 0 and s == SEMANTIC_NONE)
    print(f"[SPLIT_MERGE]   Noise={n_noise}, Structure={n_struct}, "
          f"Instances={n_instance}, Uncategorized={n_uncat}")

    return annotation


def _resolve_mesh_name(prim):
    """Get the mesh name for matching against annotation data.

    For Mesh prims, returns the prim name directly.
    For Xform prims, searches children for the first Mesh child.
    """
    prim_type = prim.GetTypeName()
    if prim_type == "Mesh":
        return prim.GetName()
    elif prim_type == "Xform":
        for child in prim.GetAllChildren():
            if child.GetTypeName() == "Mesh":
                return child.GetName()
    return None


def clean_scene_from_hdf5(usd_path, seg_dir):
    """Organize USD scene by annotation results into structured hierarchy.

    Creates:
      /World/scene/Instances/Instance_{sii}/  ← normal instances
      /World/scene/Structure/{Class}_{n}      ← structural prims
      /World/scene/Noise/{name}               ← noise prims
      /World/scene/Uncategorized/{name}       ← unlabeled prims
      /World/Lights/{name}                    ← all lights
      /World/Cameras/{name}                   ← all cameras
    """
    annotation = load_annotation_data(seg_dir)

    stage = Usd.Stage.Open(usd_path)
    world_prim = stage.GetPrimAtPath("/World")
    world_path = world_prim.GetPath()

    # Create target hierarchy
    scene_path = world_path.AppendChild("scene")
    instances_path = scene_path.AppendChild("Instances")
    structure_path = scene_path.AppendChild("Structure")
    noise_path = scene_path.AppendChild("Noise")
    uncategorized_path = scene_path.AppendChild("Uncategorized")
    lights_path = world_path.AppendChild("Lights")
    cameras_path = world_path.AppendChild("Cameras")

    for path, prim_type in [
        (scene_path, "Scope"),
        (instances_path, "Scope"),
        (structure_path, "Scope"),
        (noise_path, "Scope"),
        (uncategorized_path, "Scope"),
        (lights_path, "Scope"),
        (cameras_path, "Scope"),
    ]:
        stage.DefinePrim(path, prim_type)

    editor = Usd.NamespaceEditor(stage)
    created_instances = set()  # Track created Instance_N scopes

    # Counters for structural prim renaming
    struct_counters = {cls: 0 for cls in STRUCTURAL_CLASSES}

    # Stats
    stats = {"lights": 0, "cameras": 0, "noise": 0, "structure": 0,
             "instances": 0, "uncategorized": 0, "skipped": 0}

    # Process all direct children of World (snapshot to avoid mutation during iteration)
    for prim in list(world_prim.GetAllChildren()):
        prim_type = prim.GetTypeName()
        prim_name = prim.GetName()
        prim_path = prim.GetPath()

        # Skip the scopes we just created
        if prim_name in ("scene", "Lights", "Cameras"):
            continue

        # Lights
        if prim_type in LIGHT_TYPES:
            move_prim(prim_path, lights_path.AppendChild(prim_name), editor)
            stats["lights"] += 1
            continue

        # Cameras
        if prim_type == "Camera":
            move_prim(prim_path, cameras_path.AppendChild(prim_name), editor)
            stats["cameras"] += 1
            continue

        # Mesh / Xform → classify by annotation
        if prim_type in ("Mesh", "Xform"):
            mesh_name = _resolve_mesh_name(prim)

            if mesh_name and mesh_name in annotation:
                sii, semantic = annotation[mesh_name]

                # Noise
                if semantic == SEMANTIC_NOISE:
                    move_prim(prim_path, noise_path.AppendChild(prim_name), editor)
                    stats["noise"] += 1

                # Structural (Ceiling, Floor, Wall, Background)
                elif semantic in STRUCTURAL_CLASSES:
                    class_name = SEMANTIC_CLASS_NAMES[semantic]
                    idx = struct_counters[semantic]
                    struct_counters[semantic] += 1
                    new_name = f"{class_name}_{idx}"
                    move_prim(prim_path, structure_path.AppendChild(new_name), editor)
                    stats["structure"] += 1

                # Normal instance (has SII, no semantic class)
                elif sii >= 0:
                    instance_scope = instances_path.AppendChild(f"Instance_{sii}")
                    if sii not in created_instances:
                        stage.DefinePrim(instance_scope, "Xform")
                        created_instances.add(sii)
                    move_prim(prim_path, instance_scope.AppendChild(prim_name), editor)
                    stats["instances"] += 1

                # Uncategorized (SII=-1, semantic=NONE)
                else:
                    move_prim(prim_path, uncategorized_path.AppendChild(prim_name), editor)
                    stats["uncategorized"] += 1
            else:
                # Object not found in annotation — treat as uncategorized
                move_prim(prim_path, uncategorized_path.AppendChild(prim_name), editor)
                stats["uncategorized"] += 1
        else:
            stats["skipped"] += 1

    # Remove empty Xforms (bottom-up to handle nested)
    prims_to_remove = []
    all_xforms = [p for p in stage.Traverse()
                  if p.GetTypeName() == "Xform" and not list(p.GetChildren())]
    for xform in all_xforms:
        prims_to_remove.append(xform.GetPath())
    for path in prims_to_remove:
        stage.RemovePrim(path)

    # Remove empty scopes (e.g. Uncategorized if nothing was uncategorized)
    for scope_path in [uncategorized_path, noise_path]:
        scope_prim = stage.GetPrimAtPath(scope_path)
        if scope_prim and not list(scope_prim.GetChildren()):
            stage.RemovePrim(scope_path)

    stage.Save()

    print(f"[SPLIT_MERGE] Scene organized:")
    print(f"  Lights={stats['lights']}, Cameras={stats['cameras']}")
    print(f"  Instances={stats['instances']} ({len(created_instances)} groups)")
    print(f"  Structure={stats['structure']} "
          f"({', '.join(f'{SEMANTIC_CLASS_NAMES[k]}={v}' for k, v in struct_counters.items() if v > 0)})")
    print(f"  Noise={stats['noise']}, Uncategorized={stats['uncategorized']}")
    if stats["skipped"]:
        print(f"  Skipped={stats['skipped']} (unknown prim types)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Organize USD scene by annotation results into structured hierarchy"
    )
    parser.add_argument("--usd_path", required=True, help="Path to USD file")
    parser.add_argument("--seg_dir", required=True,
                        help="Segmentation directory containing "
                             "metadata_objects.csv, mesh_objects_sii.hdf5, "
                             "mesh_objects_semantic.hdf5")
    parser.add_argument("--output_path",
                        help="Output USD path (optional, overwrites input if not specified)")
    args = parser.parse_args()

    # Validate seg_dir
    required_files = ["metadata_objects.csv", "mesh_objects_sii.hdf5"]
    for fname in required_files:
        fpath = os.path.join(args.seg_dir, fname)
        if not os.path.exists(fpath):
            raise FileNotFoundError(f"Required file not found: {fpath}")

    # Copy to output if specified
    usd_file = args.usd_path
    if args.output_path:
        shutil.copy(args.usd_path, args.output_path)
        usd_file = args.output_path

    clean_scene_from_hdf5(usd_file, args.seg_dir)
    print(f"[SPLIT_MERGE] Done: {usd_file}")
