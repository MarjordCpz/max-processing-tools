#!/usr/bin/env python
"""
obj_to_hdf5.py - Parse OBJ/MTL files and export mesh data to HDF5 format.

Merged from ml-hypersim:
  - code/python/lib/obj_file_utils.py    (OBJ/MTL parsing)
  - code/python/tools/generate_mesh_from_obj.py  (HDF5 export)

Bug fixes applied:
  1. Fixed vni/vti filename crossover in HDF5 export (CRITICAL)
  2. Removed bare print(values) debug output
  3. Added fan triangulation for N-gon faces (was triangle-only)
  4. Replaced 'from pylab import *' with explicit numpy import

Usage:
  # Single file (minimal: 4 essential files)
  python obj_to_hdf5.py --in_file scene.obj --out_dir ./output

  # Single file (full: all 12 files)
  python obj_to_hdf5.py --in_file scene.obj --out_dir ./output --full

  # Batch directory (HDF5 alongside OBJ)
  python obj_to_hdf5.py --batch_dir /path/to/obj_files

  # Batch with separate HDF5 output dir + CSV report
  python obj_to_hdf5.py --batch_dir /path/to/obj_files --hdf5_dir /path/to/hdf5_out --report report.csv

  # With coordinate transform
  python obj_to_hdf5.py --in_file scene.obj --out_dir ./output --coord_transform y_up_to_z_up
"""

import argparse
import csv
import os
import sys
import time

import h5py
import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# MTL parsing
# ---------------------------------------------------------------------------

class MtlData:
    """Parsed MTL material data."""

    def __init__(self, material_param_map):
        self.material_param_map = material_param_map


def load_mtl_file(filename):
    """Parse a .mtl material library file.

    Args:
        filename: Path to the .mtl file.

    Returns:
        MtlData with material_param_map dict.
    """
    material_param_map = {}
    material_name_curr = None

    print(f"[OBJ_TO_HDF5] Parsing MTL: {filename}")

    with open(filename, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()

            # Skip comments (including BOM-prefixed comments from Unreal exports)
            if line.startswith("#") or line.startswith("\xef\xbb\xbf#"):
                continue

            values = line.split()

            if not values:
                continue

            if values[0] in ["newmtl", "newmat"]:
                material_name_curr = values[1] if len(values) > 1 else "_ERROR_MATERIAL"
                material_param_map[material_name_curr] = {}
            elif material_name_curr is not None:
                material_param_key = values[0]
                material_param_values = " ".join(values[1:]) if len(values) > 1 else ""
                material_param_map[material_name_curr][material_param_key] = material_param_values

    return MtlData(material_param_map)


# ---------------------------------------------------------------------------
# OBJ parsing
# ---------------------------------------------------------------------------

class ObjData:
    """Parsed OBJ mesh data as numpy arrays.

    Attributes:
        vertices:   (N, 3) float64 array of vertex positions.
        texcoords:  (M, 2) float64 array of texture coordinates.
        normals:    (K, 3) float64 array of vertex normals.
        faces_oi:   (F,) int array - object ID per face.
        faces_gi:   (F,) int array - group ID per face.
        faces_mi:   (F,) int array - material ID per face.
        faces_vi:   (F, 3) int array - vertex indices per face (0-indexed).
        faces_vti:  (F, 3) int array - texcoord indices per face (0-indexed).
        faces_vni:  (F, 3) int array - normal indices per face (0-indexed).
        object_names:   list of unique object names.
        group_names:    list of unique group names.
        material_names: list of unique material names.
        material_file_data: dict mapping MTL filename -> MtlData.
        material_param_map: merged dict of all material parameters.
    """

    def __init__(self):
        self.vertices = np.empty((0, 3))
        self.texcoords = np.empty((0, 2))
        self.normals = np.empty((0, 3))
        self.faces_oi = np.empty(0, dtype=int)
        self.faces_gi = np.empty(0, dtype=int)
        self.faces_mi = np.empty(0, dtype=int)
        self.faces_vi = np.empty((0, 3), dtype=int)
        self.faces_vti = np.empty((0, 3), dtype=int)
        self.faces_vni = np.empty((0, 3), dtype=int)
        self.object_names = []
        self.group_names = []
        self.material_names = []
        self.material_file_data = {}
        self.material_param_map = {}


def _parse_face_vertex(token):
    """Parse a single face vertex token into (vi, vti, vni).

    Handles all OBJ face formats:
      v1          -> (v1, 0, 0)
      v1/vt1      -> (v1, vt1, 0)
      v1//vn1     -> (v1, 0, vn1)
      v1/vt1/vn1  -> (v1, vt1, vn1)

    Returns 0 for missing indices (OBJ is 1-indexed, so 0 = absent).
    """
    w = token.split("/")
    vi, vti, vni = 0, 0, 0

    if len(w) >= 1 and w[0]:
        vi = int(w[0])
    if len(w) >= 2 and w[1]:
        vti = int(w[1])
    if len(w) >= 3 and w[2]:
        vni = int(w[2])

    return vi, vti, vni


def load_obj_file(filename, triangulate=True):
    """Parse a .obj file into an ObjData object.

    Args:
        filename: Path to the .obj file.
        triangulate: If True (default), fan-triangulate N-gon faces (N > 3).
            Always True in practice since downstream expects (F, 3) arrays.

    Returns:
        ObjData with numpy arrays for vertices, faces, etc.
    """
    _vertices = []
    _texcoords = []
    _normals = []
    _faces = []

    _material_files = []
    _material_names = []
    _object_names = []
    _group_names = []

    object_name_curr = "_NULL_OBJECT"
    group_name_curr = "_NULL_GROUP"
    material_name_curr = "_NULL_MATERIAL"

    print(f"[OBJ_TO_HDF5] Parsing OBJ: {filename}")

    with open(filename, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()

            # Skip comments (including BOM-prefixed comments from Unreal exports)
            if line.startswith("#") or line.startswith("\xef\xbb\xbf#"):
                continue

            values = line.split()

            if not values:
                continue

            # --- Material library reference ---
            if values[0] in ["mtllib", "matlib"]:
                material_file = values[1] if len(values) > 1 else "_ERROR_MATERIAL_FILE"
                _material_files.append(material_file)

            # --- Vertex position ---
            elif values[0] == "v":
                if len(values) >= 4:
                    try:
                        vertex = [float(values[1]), float(values[2]), float(values[3])]
                    except ValueError:
                        print(f"[OBJ_TO_HDF5] WARNING: Bad vertex: {line}")
                        vertex = [0.0, 0.0, 0.0]
                else:
                    print(f"[OBJ_TO_HDF5] WARNING: Bad vertex: {line}")
                    vertex = [0.0, 0.0, 0.0]
                _vertices.append(vertex)

            # --- Vertex normal ---
            elif values[0] == "vn":
                if len(values) >= 4:
                    try:
                        normal = [float(values[1]), float(values[2]), float(values[3])]
                    except ValueError:
                        print(f"[OBJ_TO_HDF5] WARNING: Bad normal: {line}")
                        normal = [0.0, 0.0, 0.0]
                else:
                    print(f"[OBJ_TO_HDF5] WARNING: Bad normal: {line}")
                    normal = [0.0, 0.0, 0.0]
                _normals.append(normal)

            # --- Texture coordinate ---
            elif values[0] == "vt":
                if len(values) >= 3:
                    try:
                        # Only use first 2 components (ignore optional 3rd w component)
                        texcoord = [float(values[1]), float(values[2])]
                    except ValueError:
                        print(f"[OBJ_TO_HDF5] WARNING: Bad texcoord: {line}")
                        texcoord = [0.0, 0.0]
                else:
                    print(f"[OBJ_TO_HDF5] WARNING: Bad texcoord: {line}")
                    texcoord = [0.0, 0.0]
                _texcoords.append(texcoord)

            # --- Object name ---
            elif values[0] == "o":
                object_name_curr = values[1] if len(values) > 1 else "_ERROR_OBJECT"
                _object_names.append(object_name_curr)

            # --- Group name ---
            elif values[0] == "g":
                group_name_curr = values[1] if len(values) > 1 else "_ERROR_GROUP"
                _group_names.append(group_name_curr)

            # --- Material assignment ---
            elif values[0] in ("usemtl", "usemat"):
                material_name_curr = values[1] if len(values) > 1 else "_ERROR_MATERIAL"
                _material_names.append(material_name_curr)

            # --- Face ---
            elif values[0] == "f":
                face_vis = []
                face_vtis = []
                face_vnis = []

                for token in values[1:]:
                    try:
                        vi, vti, vni = _parse_face_vertex(token)
                    except ValueError:
                        print(f"[OBJ_TO_HDF5] WARNING: Bad face vertex '{token}' in: {line}")
                        vi, vti, vni = 0, 0, 0
                    face_vis.append(vi)
                    face_vtis.append(vti)
                    face_vnis.append(vni)

                n_verts = len(face_vis)

                if n_verts < 3:
                    print(f"[OBJ_TO_HDF5] WARNING: Degenerate face (< 3 verts): {line}")
                    continue

                # Fan triangulation: for N vertices, generate N-2 triangles
                # Triangle: 1 iteration. Quad: 2 iterations. N-gon: N-2 iterations.
                for i in range(1, n_verts - 1):
                    tri_vi = [face_vis[0], face_vis[i], face_vis[i + 1]]
                    tri_vti = [face_vtis[0], face_vtis[i], face_vtis[i + 1]]
                    tri_vni = [face_vnis[0], face_vnis[i], face_vnis[i + 1]]
                    _faces.append((
                        object_name_curr, group_name_curr, material_name_curr,
                        tri_vi, tri_vti, tri_vni
                    ))

    # --- Post-processing ---

    # Load referenced material files
    material_file_data = {}
    material_param_map = {}
    obj_dir = os.path.dirname(os.path.abspath(filename))

    for material_file in _material_files:
        mtl_path = os.path.join(obj_dir, material_file)
        if os.path.exists(mtl_path):
            mtl_data = load_mtl_file(mtl_path)
            material_file_data[material_file] = mtl_data
            material_param_map.update(mtl_data.material_param_map)
        else:
            print(f"[OBJ_TO_HDF5] WARNING: MTL file not found: {mtl_path}")

    # Uniquify names (preserve order)
    object_names = pd.Series(_object_names).drop_duplicates().tolist() if _object_names else []
    group_names = pd.Series(_group_names).drop_duplicates().tolist() if _group_names else []
    material_names = pd.Series(_material_names).drop_duplicates().tolist() if _material_names else []

    # Build result
    result = ObjData()
    result.vertices = np.array(_vertices) if _vertices else np.empty((0, 3))
    result.texcoords = np.array(_texcoords) if _texcoords else np.empty((0, 2))
    result.normals = np.array(_normals) if _normals else np.empty((0, 3))

    result.object_names = object_names
    result.group_names = group_names
    result.material_names = material_names
    result.material_file_data = material_file_data
    result.material_param_map = material_param_map

    if _faces:
        object_name_id_map = dict(zip(object_names, range(len(object_names))))
        group_name_id_map = dict(zip(group_names, range(len(group_names))))
        material_name_id_map = dict(zip(material_names, range(len(material_names))))

        object_name_id_map["_NULL_OBJECT"] = -1
        group_name_id_map["_NULL_GROUP"] = -1
        material_name_id_map["_NULL_MATERIAL"] = -1

        result.faces_oi = np.array([object_name_id_map[f[0]] for f in _faces])
        result.faces_gi = np.array([group_name_id_map[f[1]] for f in _faces])
        result.faces_mi = np.array([material_name_id_map[f[2]] for f in _faces])
        result.faces_vi = np.array([f[3] for f in _faces]) - 1   # OBJ is 1-indexed -> 0-indexed
        result.faces_vti = np.array([f[4] for f in _faces]) - 1
        result.faces_vni = np.array([f[5] for f in _faces]) - 1

    print(f"[OBJ_TO_HDF5] Loaded: {len(result.vertices)} vertices, "
          f"{len(result.normals)} normals, {len(result.texcoords)} texcoords, "
          f"{len(result.faces_vi)} faces")

    return result


# ---------------------------------------------------------------------------
# Coordinate transforms
# ---------------------------------------------------------------------------

def transform_y_up_to_z_up(obj_data):
    """Convert from Y-up to Z-up coordinate system.

    Transform: (x, y, z) -> (x, -z, y)
    Proof: Y-up (0,1,0) -> (0,0,1) = Z-up. Correct.
    """
    if obj_data.vertices.size > 0:
        x = obj_data.vertices[:, 0].copy()
        y = obj_data.vertices[:, 1].copy()
        z = obj_data.vertices[:, 2].copy()
        obj_data.vertices = np.column_stack([x, -z, y])
    if obj_data.normals.size > 0:
        nx = obj_data.normals[:, 0].copy()
        ny = obj_data.normals[:, 1].copy()
        nz = obj_data.normals[:, 2].copy()
        obj_data.normals = np.column_stack([nx, -nz, ny])
    return obj_data


def transform_z_up_to_y_up(obj_data):
    """Convert from Z-up to Y-up coordinate system.

    Transform: (x, y, z) -> (x, z, -y)
    Proof: Z-up (0,0,1) -> (0,1,0) = Y-up. Correct.
    """
    if obj_data.vertices.size > 0:
        x = obj_data.vertices[:, 0].copy()
        y = obj_data.vertices[:, 1].copy()
        z = obj_data.vertices[:, 2].copy()
        obj_data.vertices = np.column_stack([x, z, -y])
    if obj_data.normals.size > 0:
        nx = obj_data.normals[:, 0].copy()
        ny = obj_data.normals[:, 1].copy()
        nz = obj_data.normals[:, 2].copy()
        obj_data.normals = np.column_stack([nx, nz, -ny])
    return obj_data


# ---------------------------------------------------------------------------
# HDF5 + CSV export
# ---------------------------------------------------------------------------

def export_to_hdf5(obj_data, out_dir, full=False, compress=True, vertex_dtype="float64"):
    """Export ObjData to HDF5 files and CSV metadata.

    By default, exports only the 4 files consumed by downstream tools:
      mesh_vertices.hdf5, mesh_faces_vi.hdf5, mesh_faces_oi.hdf5,
      metadata_objects.csv

    With full=True, exports all 12 files (9 HDF5 + 3 CSV).

    Args:
        compress: Enable gzip compression (level 4) for HDF5 datasets.
        vertex_dtype: Data type for vertex positions ("float32" or "float64").
    """
    os.makedirs(out_dir, exist_ok=True)

    compression_opts = {"compression": "gzip", "compression_opts": 4} if compress else {}

    # Optionally downcast vertices to float32
    vertices = obj_data.vertices
    if vertex_dtype == "float32" and vertices.size > 0:
        vertices = vertices.astype(np.float32)

    # Essential HDF5 files (always exported)
    hdf5_map = {
        "mesh_vertices.hdf5":  vertices,
        "mesh_faces_oi.hdf5":  obj_data.faces_oi,
        "mesh_faces_vi.hdf5":  obj_data.faces_vi,
    }

    # Full-mode extras — NOTE: vti/vni filenames are now correctly matched to data
    # (Original ml-hypersim had these crossed: vni var -> vti file, vti var -> vni file)
    if full:
        hdf5_map.update({
            "mesh_texcoords.hdf5": obj_data.texcoords,
            "mesh_normals.hdf5":   obj_data.normals,
            "mesh_faces_gi.hdf5":  obj_data.faces_gi,
            "mesh_faces_mi.hdf5":  obj_data.faces_mi,
            "mesh_faces_vti.hdf5": obj_data.faces_vti,
            "mesh_faces_vni.hdf5": obj_data.faces_vni,
        })

    for filename, data in hdf5_map.items():
        filepath = os.path.join(out_dir, filename)
        with h5py.File(filepath, "w") as f:
            f.create_dataset("dataset", data=data, **compression_opts)

    # CSV metadata — always export metadata_objects.csv
    df_objects = pd.DataFrame({"object_name": obj_data.object_names})
    df_objects.to_csv(os.path.join(out_dir, "metadata_objects.csv"), index=False)

    if full:
        df_groups = pd.DataFrame({"group_name": obj_data.group_names})
        df_groups.to_csv(os.path.join(out_dir, "metadata_groups.csv"), index=False)

        if obj_data.material_param_map:
            df_materials = pd.DataFrame.from_dict(obj_data.material_param_map, orient="index")
            if obj_data.material_names:
                valid_names = [n for n in obj_data.material_names if n in df_materials.index]
                if valid_names:
                    df_materials_ = df_materials.loc[valid_names].rename_axis("material_name").reset_index()
                else:
                    df_materials_ = pd.DataFrame(columns=["material_name"])
            else:
                df_materials_ = df_materials.rename_axis("material_name").reset_index()
            df_materials_.to_csv(os.path.join(out_dir, "metadata_materials.csv"), index=False)
        else:
            pd.DataFrame(columns=["material_name"]).to_csv(
                os.path.join(out_dir, "metadata_materials.csv"), index=False
            )

    n_hdf5 = len(hdf5_map)
    n_csv = 3 if full else 1
    print(f"[OBJ_TO_HDF5] Exported {n_hdf5} HDF5 + {n_csv} CSV files to: {out_dir}")


def generate_initial_segmentation(obj_data, group_info_csv, out_dir):
    """Generate initial mesh_objects_sii.hdf5 from group info CSV.

    Assigns same semantic_instance_id (starting from 1) to objects sharing a group.
    Ungrouped objects get -1.
    """
    # Read group_info.csv -> dict: object_name -> group_name
    group_map = {}
    with open(group_info_csv, "r", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        next(reader)  # skip header
        for row in reader:
            if len(row) >= 2:
                group_map[row[0]] = row[1]

    # Assign same SII to objects sharing a group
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

    # Save mesh_objects_sii.hdf5
    os.makedirs(out_dir, exist_ok=True)
    sii_path = os.path.join(out_dir, "mesh_objects_sii.hdf5")
    with h5py.File(sii_path, "w") as f:
        f.create_dataset("dataset", data=sii_array)

    n_grouped = int(np.sum(sii_array != -1))
    n_groups = len(group_to_sii)
    print(f"[OBJ_TO_HDF5] Generated initial segmentation: "
          f"{n_grouped}/{len(sii_array)} objects in {n_groups} groups -> {sii_path}")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Convert OBJ files to HDF5 format for Hypersim pipeline."
    )
    parser.add_argument("--in_file", help="Path to a single .obj file")
    parser.add_argument("--out_dir", help="Output directory for HDF5/CSV files")
    parser.add_argument("--batch_dir", help="Directory containing .obj files for batch processing")
    parser.add_argument("--hdf5_dir", help="HDF5 output root directory (batch mode; default: <batch_dir>/hdf5)")
    parser.add_argument("--report", help="Path to write CSV timing report (batch mode)")
    parser.add_argument(
        "--full",
        action="store_true",
        default=False,
        help="Export all 12 files (default: only 4 essential files used by downstream)",
    )
    parser.add_argument(
        "--coord_transform",
        choices=["none", "y_up_to_z_up", "z_up_to_y_up"],
        default="none",
        help="Coordinate system transformation (default: none)",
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
    args = parser.parse_args()

    def _convert_one(obj_file, out_dir):
        """Convert a single OBJ file to HDF5.

        Returns:
            (n_vertices, n_faces, duration_sec, status)
        """
        t0 = time.time()
        try:
            obj_data = load_obj_file(obj_file)
            if args.coord_transform == "y_up_to_z_up":
                transform_y_up_to_z_up(obj_data)
            elif args.coord_transform == "z_up_to_y_up":
                transform_z_up_to_y_up(obj_data)
            export_to_hdf5(obj_data, out_dir, full=args.full,
                           compress=not args.no_compress,
                           vertex_dtype=args.vertex_dtype)
            # Auto-detect group_info.csv and generate initial segmentation
            obj_basename = os.path.splitext(os.path.basename(obj_file))[0]
            obj_dir_path = os.path.dirname(os.path.abspath(obj_file))
            group_csv = os.path.join(obj_dir_path, obj_basename + "_group_info.csv")
            if os.path.exists(group_csv):
                generate_initial_segmentation(obj_data, group_csv, out_dir)
            duration = time.time() - t0
            return (len(obj_data.vertices), len(obj_data.faces_vi), duration, "success")
        except Exception as e:
            duration = time.time() - t0
            print(f"[OBJ_TO_HDF5] ERROR converting {obj_file}: {e}", file=sys.stderr)
            return (0, 0, duration, f"error: {e}")

    if args.batch_dir:
        # Batch mode: find all .obj files recursively
        obj_files = []
        for root, _dirs, files in os.walk(args.batch_dir):
            for f in files:
                if f.lower().endswith(".obj"):
                    obj_files.append(os.path.join(root, f))

        if not obj_files:
            print(f"[OBJ_TO_HDF5] No .obj files found in {args.batch_dir}")
            return

        hdf5_root = args.hdf5_dir if args.hdf5_dir else os.path.join(args.batch_dir, "hdf5")
        print(f"[OBJ_TO_HDF5] Found {len(obj_files)} OBJ files")
        print(f"[OBJ_TO_HDF5] HDF5 output root: {hdf5_root}")

        results = []
        for obj_file in sorted(obj_files):
            basename = os.path.basename(os.path.dirname(obj_file))
            out_dir = os.path.join(hdf5_root, basename)
            print(f"[OBJ_TO_HDF5] Processing: {obj_file} -> {out_dir}")
            n_verts, n_faces, duration, status = _convert_one(obj_file, out_dir)
            results.append((obj_file, out_dir, n_verts, n_faces, duration, status))
            print(f"[OBJ_TO_HDF5]   -> {status} ({duration:.2f}s, {n_verts} verts, {n_faces} faces)")

        # Print summary
        total_time = sum(r[4] for r in results)
        n_ok = sum(1 for r in results if r[5] == "success")
        n_err = len(results) - n_ok
        print(f"\n[OBJ_TO_HDF5] Batch complete: {n_ok} success, {n_err} errors, {total_time:.1f}s total")

        # Write CSV report
        report_path = args.report
        if not report_path:
            report_path = os.path.join(hdf5_root, "conversion_report.csv")
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        with open(report_path, "w", newline="") as csvf:
            writer = csv.writer(csvf)
            writer.writerow(["obj_file", "hdf5_dir", "vertices", "faces", "duration_sec", "status"])
            for row in results:
                writer.writerow(row)
        print(f"[OBJ_TO_HDF5] Report written: {report_path}")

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
