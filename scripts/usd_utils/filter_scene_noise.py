import numpy as np
from scipy.ndimage import label


def classify_points_2d(points_3d, plane='xy', grid_resolution=0.1):
    """Cluster 3D points by projecting onto a 2D plane and return per-point labels.

    Uses a 2D histogram to find connected components, then scores each cluster
    by a weighted combination of size, area, and density to identify the main one.

    Args:
        points_3d: (N, 3) array of 3D points.
        plane: Projection plane, 'xy' or 'xz'.
        grid_resolution: Histogram bin width (meters).

    Returns:
        (labels, main_label) where *labels* is an int array of length N
        (0 = unassigned, 1..K = cluster id) and *main_label* is the cluster
        id with the highest combined score, or 0 if no clusters were found.
    """
    n = len(points_3d)
    out_labels = np.zeros(n, dtype=int)
    if n == 0:
        return out_labels, 0

    if plane == 'xy':
        points_plane = points_3d[:, 0:2]
    elif plane == 'xz':
        points_plane = np.column_stack([points_3d[:, 0], points_3d[:, 2]])
    else:
        raise ValueError("Invalid plane parameter. Allowed values are 'xy' and 'xz'.")

    min_vals = np.min(points_plane, axis=0)
    max_vals = np.max(points_plane, axis=0)

    epsilon = 1e-10
    bins = [
        np.arange(mn, mx + grid_resolution + epsilon, grid_resolution)
        for mn, mx in zip(min_vals, max_vals)
    ]

    density, edge1, edge2 = np.histogram2d(
        points_plane[:, 0], points_plane[:, 1], bins=bins
    )
    edges = [edge1, edge2]

    non_zero_density = density > 0
    labeled_array, num_features = label(non_zero_density)

    if num_features == 0:
        return out_labels, 0

    # Vectorized point-to-label mapping
    idx0 = np.searchsorted(edges[0], points_plane[:, 0], side='right') - 1
    idx1 = np.searchsorted(edges[1], points_plane[:, 1], side='right') - 1
    valid = (
        (idx0 >= 0) & (idx0 < labeled_array.shape[0]) &
        (idx1 >= 0) & (idx1 < labeled_array.shape[1])
    )
    out_labels[valid] = labeled_array[idx0[valid], idx1[valid]]

    # Score each cluster (vectorized with bincount)
    cluster_sizes = np.bincount(out_labels, minlength=num_features + 1)[1:].astype(float)
    cell_labels_flat = labeled_array.ravel()
    cluster_cell_counts = np.bincount(cell_labels_flat, minlength=num_features + 1)[1:]
    cluster_areas = cluster_cell_counts * (grid_resolution ** 2)
    cluster_densities = cluster_sizes / (cluster_areas + 1e-6)

    max_size = np.max(cluster_sizes) if np.max(cluster_sizes) > 0 else 1.0
    max_area = np.max(cluster_areas) if np.max(cluster_areas) > 0 else 1.0
    max_density = np.max(cluster_densities) if np.max(cluster_densities) > 0 else 1.0

    normalized_sizes = cluster_sizes / max_size
    normalized_areas = cluster_areas / max_area
    normalized_densities = cluster_densities / max_density

    combined_scores = (
        0.5 * normalized_sizes +
        0.3 * normalized_areas +
        0.2 * normalized_densities
    )
    main_cluster_idx = int(np.argmax(combined_scores))
    main_label = main_cluster_idx + 1  # labels are 1-based

    return out_labels, main_label


def filter_free_noise(pcd, plane='xy', grid_resolution=0.1, visualize=False):
    """Remove noise clusters from an Open3D point cloud by 2D histogram clustering.

    Args:
        pcd: Open3D PointCloud object.
        plane: Projection plane, 'xy' or 'xz'.
        grid_resolution: Histogram bin width (meters).
        visualize: If True, write per-cluster PLY files to _debug/.

    Returns:
        The input pcd with points filtered to the main cluster only.
    """
    import open3d as o3d

    points = np.array(pcd.points)
    if len(points) == 0:
        print(f"[GRGenerator: Filter Scene Noise] Empty point cloud, skipping {plane} filter.")
        return pcd

    labels, main_label = classify_points_2d(points, plane=plane, grid_resolution=grid_resolution)

    if main_label == 0:
        print(f"[GRGenerator: Filter Scene Noise] No clusters found in {plane} plane, skipping.")
        return pcd

    main_mask = labels == main_label
    main_points = points[main_mask]

    if visualize:
        num_features = int(labels.max())
        for k in range(1, num_features + 1):
            cluster_pts = points[labels == k]
            pcd_cluster = o3d.geometry.PointCloud()
            pcd_cluster.points = o3d.utility.Vector3dVector(cluster_pts)
            score_tag = f"cluster_{k}"
            print(f"[DEBUG] Filtered scene saved to _debug/filtered_scene_{score_tag}.ply.")
            o3d.io.write_point_cloud(f"_debug/filtered_scene_{score_tag}.ply", pcd_cluster)

    pcd.points = o3d.utility.Vector3dVector(main_points)
    print(f"[GRGenerator: Filter Scene Noise] Filter the free noise in {plane} plane. "
          f"Kept {len(main_points)}/{len(points)} points.")
    return pcd


def filter_noise_from_scene_pcd(scene_pcd, grid_resolution=0.1):
    """Two-pass noise removal (XY then XZ) on an Open3D point cloud."""
    scene_pcd = filter_free_noise(scene_pcd, plane='xy', grid_resolution=grid_resolution, visualize=False)
    scene_pcd = filter_free_noise(scene_pcd, plane='xz', grid_resolution=grid_resolution, visualize=False)
    print("[GRGenerator: Filter Scene Noise] Get scene pcd without noise.")
    return scene_pcd


# ---------------------------------------------------------------------------
# Rasterization helpers (shared by AABB filter and legacy face-coverage)
# ---------------------------------------------------------------------------

def _project_to_plane(pts_3d, plane):
    """Project (N,3) points to 2D: returns (N,2)."""
    if plane == 'xy':
        return pts_3d[:, 0:2]
    elif plane == 'xz':
        return pts_3d[:, [0, 2]]
    raise ValueError(f"Invalid plane: {plane}")


def _compute_edges(global_min_2d, global_max_2d, resolution):
    """Compute histogram bin edges for both axes.

    If the number of bins on any axis would exceed MAX_BINS_PER_AXIS, the
    resolution is automatically coarsened to keep memory bounded.
    """
    MAX_BINS_PER_AXIS = 20000
    eps = 1e-10
    edges = []
    for mn, mx in zip(global_min_2d, global_max_2d):
        span = mx - mn
        n_bins = int(span / resolution) + 1
        if n_bins > MAX_BINS_PER_AXIS:
            coarse_res = span / MAX_BINS_PER_AXIS
            print(f"[USD_TO_HDF5] WARNING: grid axis span={span:.1f} too large for "
                  f"resolution={resolution}, coarsening to {coarse_res:.4f}")
            edges.append(np.arange(mn, mx + coarse_res + eps, coarse_res))
        else:
            edges.append(np.arange(mn, mx + resolution + eps, resolution))
    return edges


def _cell_range(fmin_2d, fmax_2d, edges):
    """Map a 2D bbox [fmin, fmax] to inclusive grid cell index ranges.

    Returns (i_min, i_max, j_min, j_max) clamped to valid grid bounds.
    """
    i_min = max(int(np.searchsorted(edges[0], fmin_2d[0], side='right') - 1), 0)
    i_max = min(int(np.searchsorted(edges[0], fmax_2d[0], side='right') - 1),
                len(edges[0]) - 2)
    j_min = max(int(np.searchsorted(edges[1], fmin_2d[1], side='right') - 1), 0)
    j_max = min(int(np.searchsorted(edges[1], fmax_2d[1], side='right') - 1),
                len(edges[1]) - 2)
    return i_min, i_max, j_min, j_max


def _vote_bbox_on_plane(bbox_list, plane, resolution, majority_threshold):
    """For a single plane, return a set of bbox_list indices that PASS (should be kept).

    Args:
        bbox_list: [(prim_path, prim_name, bbox(2,3)), ...]
        plane: 'xy' or 'xz'
        resolution: grid cell size in meters
        majority_threshold: fraction of bbox cells in main cluster to pass
    """
    # Global bbox from all prims
    all_mins = np.array([b[2][0] for b in bbox_list])
    all_maxs = np.array([b[2][1] for b in bbox_list])
    global_min = all_mins.min(axis=0)
    global_max = all_maxs.max(axis=0)

    gmin_2d = _project_to_plane(global_min.reshape(1, 3), plane)[0]
    gmax_2d = _project_to_plane(global_max.reshape(1, 3), plane)[0]
    edges = _compute_edges(gmin_2d, gmax_2d, resolution)

    grid_shape = (len(edges[0]) - 1, len(edges[1]) - 1)
    if grid_shape[0] <= 0 or grid_shape[1] <= 0:
        return set(range(len(bbox_list)))

    # Build density grid from AABBs
    density = np.zeros(grid_shape, dtype=np.float64)
    for _path, _name, bbox in bbox_list:
        proj_min = _project_to_plane(bbox[0].reshape(1, 3), plane)[0]
        proj_max = _project_to_plane(bbox[1].reshape(1, 3), plane)[0]
        i_min, i_max, j_min, j_max = _cell_range(proj_min, proj_max, edges)
        if i_min <= i_max and j_min <= j_max:
            density[i_min:i_max + 1, j_min:j_max + 1] += 1

    # Connected components & scoring
    labeled_array, num_features = label(density > 0)
    if num_features == 0:
        return set(range(len(bbox_list)))

    cluster_sizes = np.zeros(num_features, dtype=np.float64)
    cluster_areas = np.zeros(num_features, dtype=np.float64)
    for k in range(num_features):
        mask = labeled_array == (k + 1)
        cluster_sizes[k] = density[mask].sum()
        cluster_areas[k] = mask.sum() * resolution ** 2

    cluster_densities = cluster_sizes / (cluster_areas + 1e-6)
    max_size = max(cluster_sizes.max(), 1.0)
    max_area = max(cluster_areas.max(), 1.0)
    max_density = max(cluster_densities.max(), 1.0)

    scores = (
        0.5 * (cluster_sizes / max_size) +
        0.3 * (cluster_areas / max_area) +
        0.2 * (cluster_densities / max_density)
    )
    main_label = int(np.argmax(scores)) + 1  # 1-based

    # Vote each prim
    passed = set()
    for i, (_path, _name, bbox) in enumerate(bbox_list):
        proj_min = _project_to_plane(bbox[0].reshape(1, 3), plane)[0]
        proj_max = _project_to_plane(bbox[1].reshape(1, 3), plane)[0]
        i_min, i_max, j_min, j_max = _cell_range(proj_min, proj_max, edges)

        if i_min > i_max or j_min > j_max:
            passed.add(i)
            continue

        sub = labeled_array[i_min:i_max + 1, j_min:j_max + 1]
        fraction = (sub == main_label).sum() / max(sub.size, 1)
        if fraction >= majority_threshold:
            passed.add(i)

    return passed


def _fill_bbox_report(report, bbox_list, keep_paths, grid_resolution, majority_threshold):
    """Populate the report dict with per-prim decisions and summary."""
    prims_info = []
    removed_names = []
    for path, name, _bbox in bbox_list:
        kept = path in keep_paths
        prims_info.append({
            "prim_name": name,
            "prim_path": path,
            "kept": kept,
        })
        if not kept:
            removed_names.append(name)

    report["prims"] = prims_info
    report["summary"] = {
        "total_prims": len(bbox_list),
        "kept_prims": len(bbox_list) - len(removed_names),
        "removed_prims": len(removed_names),
        "removed_names": removed_names,
        "grid_resolution": grid_resolution,
        "majority_threshold": majority_threshold,
    }


def filter_noisy_prims_by_bbox(root_prim, grid_resolution=0.1, majority_threshold=0.5,
                                report_out=None, meters_per_unit=1.0):
    """Remove noisy prims using AABB rasterization (zero mesh data loading).

    Uses compute_bbox() (UsdGeom.Imageable.ComputeWorldBound) to obtain
    axis-aligned bounding boxes directly from the USD runtime, avoiding any
    mesh vertex/face data loading.  Two-pass (XY + XZ): a prim must pass
    BOTH planes to be kept.

    Args:
        root_prim: Usd.Prim — USD prim tree root node.
        grid_resolution: Histogram bin width (meters).
        majority_threshold: Fraction of a prim's bbox cells that must belong
            to the main cluster for the prim to be kept.
        report_out: If a dict is passed, it will be filled with filtering
            details (per-prim decisions and summary).
        meters_per_unit: Stage metersPerUnit metadata (e.g. 0.01 for cm).
            All bbox coordinates are multiplied by this value so that
            grid_resolution is interpreted in metres.

    Returns:
        Set of prim path strings to keep.
    """
    from pxr import UsdGeom
    from .prim_utils import compute_bbox

    # Phase 1: Collect all Mesh prim AABBs (no vertex loading)
    bbox_list = []  # [(prim_path, prim_name, bbox(2,3)), ...]

    def _collect_mesh_bboxes(prim):
        if prim.IsA(UsdGeom.Mesh):
            bbox = compute_bbox(prim) * meters_per_unit
            if not np.any(np.isinf(bbox)) and not np.any(np.isnan(bbox)):
                bbox_list.append((str(prim.GetPath()), prim.GetName(), bbox))
        for child in prim.GetChildren():
            _collect_mesh_bboxes(child)

    _collect_mesh_bboxes(root_prim)

    if len(bbox_list) <= 1:
        keep_paths = {b[0] for b in bbox_list}
        if report_out is not None:
            _fill_bbox_report(report_out, bbox_list, keep_paths,
                              grid_resolution, majority_threshold)
        return keep_paths

    # Two-pass: XY and XZ — prim must pass both planes
    passed_xy = _vote_bbox_on_plane(bbox_list, 'xy', grid_resolution, majority_threshold)
    passed_xz = _vote_bbox_on_plane(bbox_list, 'xz', grid_resolution, majority_threshold)
    keep_indices = passed_xy & passed_xz

    # Safety guard: if filtering would remove ALL prims, skip
    if not keep_indices:
        print("[USD_TO_HDF5] WARNING: AABB noise filter would remove ALL prims — skipping filter.")
        keep_indices = set(range(len(bbox_list)))

    keep_paths = {bbox_list[i][0] for i in keep_indices}

    removed = [bbox_list[i][1] for i in range(len(bbox_list)) if i not in keep_indices]
    if removed:
        print(f"[USD_TO_HDF5] AABB noise filter removed {len(removed)} prim(s): {removed}")
    else:
        print("[USD_TO_HDF5] AABB noise filter: all prims passed.")

    if report_out is not None:
        _fill_bbox_report(report_out, bbox_list, keep_paths,
                          grid_resolution, majority_threshold)

    return keep_paths
