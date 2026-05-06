#!/usr/bin/env python
"""
usd_to_hdf5.py - Parse USD files and export mesh data to HDF5 format.

Produces the essential 4 files only (matching OBJ→HDF5 output):
  mesh_vertices.hdf5, mesh_faces_vi.hdf5, mesh_faces_oi.hdf5,
  metadata_objects.csv

Data flow:
  USD file → Usd.Stage.Open()
    → recursive_parse_per_prim(root)   # List[PrimMeshData]
    → merge to ObjData with per-face object IDs
    → coord_transform (auto-detect from stage upAxis)
    → export_to_hdf5(obj_data, out_dir)

Usage:
  # Single file
  python usd_to_hdf5.py --in_file scene.usd --out_dir ./output

  # Batch directory
  python usd_to_hdf5.py --batch_dir /path/to/usd_files --hdf5_dir /path/to/hdf5_out

  # With explicit coordinate transform
  python usd_to_hdf5.py --in_file scene.usd --out_dir ./output --coord_transform none
"""

import argparse
import csv
import json
import os
import sys
import time

# Ensure scripts/ is on sys.path for sibling imports (obj_to_hdf5, usd_utils)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import h5py
import numpy as np

from pxr import Usd, UsdGeom

# Reuse ObjData and export_to_hdf5 from the OBJ pipeline
from obj_to_hdf5 import ObjData, export_to_hdf5, transform_y_up_to_z_up, transform_z_up_to_y_up
from usd_utils.prim_utils import recursive_parse_per_prim
from usd_utils.filter_scene_noise import filter_noisy_prims_by_bbox


# ---------------------------------------------------------------------------
# Group extraction from prim path
# ---------------------------------------------------------------------------

def _extract_group_from_path(prim_path, root_path):
    """Extract first-level Xform name under root as group name.

    e.g. root="/World", path="/World/Table/Leg01" → "Table"
         root="/World", path="/World/Lamp"        → ""
    """
    suffix = prim_path[len(root_path):]
    parts = [p for p in suffix.split("/") if p]
    if len(parts) >= 2:
        return parts[0]
    return ""


# ---------------------------------------------------------------------------
# USD → ObjData
# ---------------------------------------------------------------------------

def _find_root_prim(stage):
    """Find the best root prim for traversal.

    Tries /World first (Omniverse convention), then the stage's default prim,
    then falls back to the pseudo-root.
    """
    world = stage.GetPrimAtPath("/World")
    if world and world.IsValid():
        return world

    default = stage.GetDefaultPrim()
    if default and default.IsValid():
        return default

    return stage.GetPseudoRoot()


def load_usd_file(filename, preprocess_fn=None):
    """Parse a USD file into an ObjData object.

    Extracts per-prim meshes, fan-triangulates N-gons, merges into a single
    ObjData with per-face object IDs derived from prim leaf names.

    No metersPerUnit scaling is applied (matches OBJ pipeline behavior).

    Args:
        filename: Path to the USD file.
        preprocess_fn: Optional callable(root_prim, meters_per_unit) -> Set[str]
            that returns a set of prim paths to keep.  Mesh prims not in the
            set are skipped during parsing (zero mesh data loaded for them).

    Returns:
        (ObjData, up_axis_str, group_map) where up_axis_str is "Y" or "Z"
        and group_map is dict[str, str] mapping object_name → group_name.
    """
    print(f"[USD_TO_HDF5] Opening: {filename}")
    stage = Usd.Stage.Open(str(filename))
    if stage is None:
        raise RuntimeError(f"Failed to open USD stage: {filename}")

    up_axis = UsdGeom.GetStageUpAxis(stage)  # "Y" or "Z"
    meters_per_unit = stage.GetMetadata("metersPerUnit") or 1.0
    print(f"[USD_TO_HDF5] Stage upAxis: {up_axis}, metersPerUnit: {meters_per_unit}")

    root = _find_root_prim(stage)
    print(f"[USD_TO_HDF5] Root prim: {root.GetPath()}")

    prefilter_set = None
    if preprocess_fn is not None:
        prefilter_set = preprocess_fn(root, meters_per_unit)
        print(f"[USD_TO_HDF5] AABB prefilter: keeping {len(prefilter_set)} prim paths")

    prim_list = recursive_parse_per_prim(root, prefilter_set=prefilter_set)
    print(f"[USD_TO_HDF5] Parsed {len(prim_list)} mesh prims")

    if not prim_list:
        print("[USD_TO_HDF5] WARNING: No mesh prims found in stage")
        result = ObjData()
        return result, up_axis, {}

    # Build object name list (unique, order-preserved) and group map
    root_path = str(root.GetPath())
    seen_names = {}
    object_names = []
    group_map = {}  # object_name → group_name
    for pm in prim_list:
        if pm.prim_name not in seen_names:
            seen_names[pm.prim_name] = len(object_names)
            object_names.append(pm.prim_name)
            group_map[pm.prim_name] = _extract_group_from_path(pm.prim_path, root_path)

    # Merge all prims into single arrays
    all_vertices = []
    all_faces_vi = []
    all_faces_oi = []
    vertex_offset = 0

    for pm in prim_list:
        n_verts = len(pm.vertices)
        if n_verts == 0:
            continue

        all_vertices.append(pm.vertices)
        obj_id = seen_names[pm.prim_name]

        # Fan-triangulate using faceVertexCounts
        idx = 0
        for count in pm.face_vertex_counts:
            face_indices = pm.face_vertex_indices[idx:idx + count]
            # Fan: vertex 0 is the pivot, generate (count-2) triangles
            for i in range(1, count - 1):
                tri = [
                    face_indices[0] + vertex_offset,
                    face_indices[i] + vertex_offset,
                    face_indices[i + 1] + vertex_offset,
                ]
                all_faces_vi.append(tri)
                all_faces_oi.append(obj_id)
            idx += count

        vertex_offset += n_verts

    # Assemble ObjData
    result = ObjData()
    result.vertices = np.vstack(all_vertices) if all_vertices else np.empty((0, 3))
    result.faces_vi = np.array(all_faces_vi, dtype=int) if all_faces_vi else np.empty((0, 3), dtype=int)
    result.faces_oi = np.array(all_faces_oi, dtype=int) if all_faces_oi else np.empty(0, dtype=int)
    result.object_names = object_names

    print(f"[USD_TO_HDF5] Loaded: {len(result.vertices)} vertices, "
          f"{len(result.faces_vi)} faces, {len(result.object_names)} objects")

    return result, up_axis, group_map


# ---------------------------------------------------------------------------
# SII generation from group map
# ---------------------------------------------------------------------------

def generate_sii_from_group_map(obj_data, group_map, out_dir):
    """Generate mesh_objects_sii.hdf5 from group_map.

    Same group → same SII (starting from 1). No group → SII = -1.
    """
    group_to_sii = {}
    sii_counter = 0
    sii_array = np.full(len(obj_data.object_names), -1, dtype=np.int64)

    for i, obj_name in enumerate(obj_data.object_names):
        group_name = group_map.get(obj_name, "")
        if group_name:
            if group_name not in group_to_sii:
                sii_counter += 1
                group_to_sii[group_name] = sii_counter
            sii_array[i] = group_to_sii[group_name]

    os.makedirs(out_dir, exist_ok=True)
    sii_path = os.path.join(out_dir, "mesh_objects_sii.hdf5")
    with h5py.File(sii_path, "w") as f:
        f.create_dataset("dataset", data=sii_array)

    n_grouped = int(np.sum(sii_array != -1))
    print(f"[USD_TO_HDF5] SII: {n_grouped}/{len(sii_array)} objects in "
          f"{len(group_to_sii)} groups -> {sii_path}")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Convert USD files to HDF5 format (essential 4 files)."
    )
    parser.add_argument("--in_file", help="Path to a single USD file (.usd/.usda/.usdc/.usdz)")
    parser.add_argument("--out_dir", help="Output directory for HDF5/CSV files")
    parser.add_argument("--batch_dir", help="Directory containing USD files for batch processing")
    parser.add_argument("--hdf5_dir", help="HDF5 output root directory (batch mode)")
    parser.add_argument("--report", help="Path to write CSV timing report (batch mode)")
    parser.add_argument(
        "--coord_transform",
        choices=["none", "y_up_to_z_up", "z_up_to_y_up", "auto"],
        default="auto",
        help="Coordinate transform (default: auto, reads stage upAxis)",
    )
    parser.add_argument(
        "--no-compress",
        action="store_true",
        help="Disable gzip compression for HDF5 datasets",
    )
    parser.add_argument(
        "--vertex-dtype",
        choices=["float32", "float64"],
        default="float32",
        help="Vertex data type (default: float32)",
    )
    parser.add_argument(
        "--preprocess",
        action="store_true",
        default=False,
        help="Enable 2D-histogram noise filtering to remove stray geometry before conversion",
    )
    parser.add_argument(
        "--grid-resolution",
        type=float,
        default=0.1,
        help="Grid cell size (meters) for noise filtering histogram (default: 0.1)",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        default=False,
        help="Skip scenes whose output directory already contains mesh_vertices.hdf5",
    )
    args = parser.parse_args()

    def _apply_coord_transform(obj_data, up_axis):
        """Apply coordinate transform based on args and detected upAxis."""
        if args.coord_transform == "none":
            return
        elif args.coord_transform == "y_up_to_z_up":
            transform_y_up_to_z_up(obj_data)
        elif args.coord_transform == "z_up_to_y_up":
            transform_z_up_to_y_up(obj_data)
        elif args.coord_transform == "auto":
            if up_axis == "Y":
                print("[USD_TO_HDF5] Auto: Y-up detected, applying y_up_to_z_up transform")
                transform_y_up_to_z_up(obj_data)
            else:
                print(f"[USD_TO_HDF5] Auto: {up_axis}-up detected, no transform needed")

    def _convert_one(usd_file, out_dir):
        """Convert a single USD file to HDF5.

        Returns:
            (n_vertices, n_faces, duration_sec, status)
        """
        # --skip-existing: check if output already has mesh_vertices.hdf5
        if args.skip_existing:
            marker = os.path.join(out_dir, "mesh_vertices.hdf5")
            if os.path.exists(marker):
                print(f"[USD_TO_HDF5] Skipping (already exists): {out_dir}")
                return (0, 0, 0.0, "skipped")

        t0 = time.time()
        try:
            preprocess_fn = None
            filter_report = None
            if args.preprocess:
                filter_report = {}
                preprocess_fn = lambda root, meters_per_unit: filter_noisy_prims_by_bbox(
                    root,
                    grid_resolution=args.grid_resolution,
                    report_out=filter_report,
                    meters_per_unit=meters_per_unit,
                )
            obj_data, up_axis, group_map = load_usd_file(usd_file, preprocess_fn=preprocess_fn)
            _apply_coord_transform(obj_data, up_axis)
            export_to_hdf5(obj_data, out_dir, full=False,
                           compress=not args.no_compress,
                           vertex_dtype=args.vertex_dtype)
            generate_sii_from_group_map(obj_data, group_map, out_dir)

            # Write filter report if preprocessing was enabled
            if filter_report is not None:
                report_path = os.path.join(out_dir, "filter_report.json")
                with open(report_path, "w") as rf:
                    json.dump(filter_report, rf, indent=2, ensure_ascii=False)
                print(f"[USD_TO_HDF5] Filter report: {report_path}")

            duration = time.time() - t0
            return (len(obj_data.vertices), len(obj_data.faces_vi), duration, "success")
        except Exception as e:
            duration = time.time() - t0
            print(f"[USD_TO_HDF5] ERROR converting {usd_file}: {e}", file=sys.stderr)
            return (0, 0, duration, f"error: {e}")

    if args.batch_dir:
        usd_extensions = {".usd", ".usda", ".usdc", ".usdz"}
        usd_files = []
        for root, _dirs, files in os.walk(args.batch_dir):
            for f in files:
                if os.path.splitext(f)[1].lower() in usd_extensions:
                    usd_files.append(os.path.join(root, f))

        if not usd_files:
            print(f"[USD_TO_HDF5] No USD files found in {args.batch_dir}")
            return

        hdf5_root = args.hdf5_dir if args.hdf5_dir else os.path.join(args.batch_dir, "hdf5")
        print(f"[USD_TO_HDF5] Found {len(usd_files)} USD files")
        print(f"[USD_TO_HDF5] HDF5 output root: {hdf5_root}")

        results = []
        for usd_file in sorted(usd_files):
            basename = os.path.basename(os.path.dirname(usd_file))
            out_dir = os.path.join(hdf5_root, basename)
            print(f"[USD_TO_HDF5] Processing: {usd_file} -> {out_dir}")
            n_verts, n_faces, duration, status = _convert_one(usd_file, out_dir)
            results.append((usd_file, out_dir, n_verts, n_faces, duration, status))
            print(f"[USD_TO_HDF5]   -> {status} ({duration:.2f}s, {n_verts} verts, {n_faces} faces)")

        total_time = sum(r[4] for r in results)
        n_ok = sum(1 for r in results if r[5] == "success")
        n_err = len(results) - n_ok
        print(f"\n[USD_TO_HDF5] Batch complete: {n_ok} success, {n_err} errors, {total_time:.1f}s total")

        report_path = args.report
        if not report_path:
            report_path = os.path.join(hdf5_root, "conversion_report.csv")
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        with open(report_path, "w", newline="") as csvf:
            writer = csv.writer(csvf)
            writer.writerow(["usd_file", "hdf5_dir", "vertices", "faces", "duration_sec", "status"])
            for row in results:
                writer.writerow(row)
        print(f"[USD_TO_HDF5] Report written: {report_path}")

    elif args.in_file:
        if not args.out_dir:
            print("Error: --out_dir required when using --in_file", file=sys.stderr)
            sys.exit(1)
        if not os.path.exists(args.in_file):
            print(f"Error: File not found: {args.in_file}", file=sys.stderr)
            sys.exit(1)

        _convert_one(args.in_file, args.out_dir)

    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
