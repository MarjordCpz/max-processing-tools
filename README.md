# max-preprocessing-tools

[中文说明 →](README_zh.md)

A batch preprocessing toolkit for 3ds Max scene files. Supports three conversion pipelines:

1. **Max → USD**: Convert `.max` files to `.usd` via the NVIDIA Omniverse Connector plugin
2. **Max → OBJ → HDF5**: Two-stage pipeline — export to `.obj` first, then convert to Hypersim-compatible `.hdf5` (stages run independently)
3. **USD → HDF5**: Batch-convert existing `.usd` files to `.hdf5` (follow-up step for Pipeline A)

Integrates with rclone for a complete download → extract → convert → upload workflow against any S3-compatible object storage.

## Requirements

- **Git Bash** (all shell scripts run in Git Bash on Windows)
- **3ds Max** with NVIDIA Omniverse Connector plugin installed
  - Official docs: [Omniverse 3ds Max Connector](https://docs.omniverse.nvidia.com/connect/latest/3ds-max.html)
  - Plugin download: [NGC Catalog — omni_3ds_max_connector](https://catalog.ngc.nvidia.com/orgs/nvidia/teams/omniverse/resources/omni_3ds_max_connector?version=202.1.0)
- **rclone** configured with your remote storage (see `config.sh`)
- **bz.exe** (archive extractor, supports zip/rar/7z/tgz)
- **conda** with a `hypersim-env` environment containing `h5py`, `numpy`, `pandas` (required for OBJ→HDF5 pipeline)

## Configuration

All paths and parameters are centralized in `config.sh` at the root:

```bash
# Local paths
DOWNLOAD_DIR="/path/to/your/data/Downloads"
RAW_DATA_DIR="/path/to/your/data/RawData"
USD_DATA_DIR="/path/to/your/data/UsdData"

# OBJ/HDF5 pipeline paths
OBJ_DATA_DIR="/path/to/your/data/ObjData"
HDF5_DATA_DIR="/path/to/your/data/Hdf5Data"

# Python (conda env)
PYTHON_CMD="conda run --no-banner -n hypersim-env python"

# rclone remote config
RCLONE_REMOTE="your-remote"
RAW_BUCKET="YourRawBucket"
BUCKET_PREFIX="your-dataset"

# Tools
BZ_EXE="bz.exe"
MAX_EXE="3dsmax"
```

After editing these paths, all scripts pick up the new configuration automatically.

## Pipeline A: Max → USD

### 1. Download + Extract (`scripts/download.sh`)

Download raw archives from rclone remote storage and extract.

```bash
bash scripts/download.sh
# Enter start/end numbers, choose whether to delete archives after extraction
```

### 2. Convert (`scripts/convert.sh`)

Invoke 3ds Max in silent mode to batch-export `.max` → `.usd`.

```bash
# Batch mode: process all subfolders under RAW_DATA_DIR
bash scripts/convert.sh

# Direct mode: specify input/output paths
bash scripts/convert.sh /path/to/max/files /path/to/output
```

### 3. Upload (`scripts/upload.sh`)

```bash
bash scripts/upload.sh
# Enter start/end numbers
```

### 4. Clean (`scripts/clean.sh`)

```bash
bash scripts/clean.sh             # Clean everything
bash scripts/clean.sh --usd-only  # Remove USD output only
bash scripts/clean.sh --raw-only  # Remove raw data and downloads only
```

## Pipeline B: Max → OBJ → HDF5 (Two-Stage)

Exports `.max` to `.obj` first, then converts to Hypersim-format `.hdf5`. The two stages **run independently** — if 3ds Max crashes, re-running the same command resumes from where it left off (already-exported folders are skipped).

### Stage 1: Max → OBJ (3ds Max — potentially unstable)

```bash
bash scripts/convert_obj.sh --stage 1 \
    "/path/to/RawData/part1/42" \
    "/path/to/ObjData/part1/42"
```

- Output: `ObjData/{scene_number}/*.obj` + `log.txt`
- On crash: re-run the same command — already-exported folders are skipped automatically

### Stage 2: OBJ → HDF5 (Python — stable)

```bash
bash scripts/convert_obj.sh --stage 2 \
    "/path/to/ObjData/part1/42" \
    "/path/to/Hdf5Data/part1/42"
```

- Output: `Hdf5Data/{scene_name}/*.hdf5` + `conversion_report.csv`
- The CSV contains per-file vertex count, face count, duration, and status

### Run Both Stages Sequentially (backwards-compatible)

```bash
bash scripts/convert_obj.sh "/path/to/RawData/part1/42" "/path/to/ObjData/part1/42"
```

### Conversion Report Format

Stage 2 produces `conversion_report.csv` automatically:

```
obj_file,hdf5_dir,vertices,faces,duration_sec,status
/path/to/01.obj,/path/to/hdf5/01,12345,8000,2.34,success
/path/to/02.obj,/path/to/hdf5/02,0,0,0.12,error: File not found
```

## Pipeline C: USD → HDF5 (`scripts/usd_to_hdf5.py`)

Batch-converts existing `.usd` files to Hypersim-compatible `.hdf5`. Acts as the downstream step for Pipeline A. Output format is identical to Pipeline B Stage 2 — compatible with the same downstream tools.

### Usage

```bash
# Single file
python scripts/usd_to_hdf5.py --in_file scene.usd --out_dir ./output

# Batch conversion (recursively finds all .usd/.usda/.usdc/.usdz)
python scripts/usd_to_hdf5.py \
    --batch_dir /path/to/usd_files \
    --hdf5_dir  /path/to/hdf5_out

# Batch + noise filtering + resume support
python scripts/usd_to_hdf5.py \
    --batch_dir /path/to/usd_files \
    --hdf5_dir  /path/to/hdf5_out \
    --preprocess \
    --skip-existing
```

### Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `--in_file` | — | Single USD file path |
| `--out_dir` | — | Output directory (single-file mode) |
| `--batch_dir` | — | Batch mode: directory containing USD files (recursive) |
| `--hdf5_dir` | — | Batch mode: HDF5 output root directory |
| `--report` | `hdf5_dir/conversion_report.csv` | Batch timing report path |
| `--preprocess` | off | Enable AABB noise filtering (see below) |
| `--grid-resolution` | `0.1` | Noise filter grid resolution in meters |
| `--skip-existing` | off | Skip scenes where `mesh_vertices.hdf5` already exists |
| `--coord_transform` | `auto` | Coordinate transform: `auto`/`none`/`y_up_to_z_up`/`z_up_to_y_up` |
| `--vertex-dtype` | `float32` | Vertex precision |
| `--no-compress` | off | Disable HDF5 gzip compression |

### Output Files

Each scene output directory contains:

```
{scene}/
├── mesh_vertices.hdf5      # Vertex coordinates (V, 3)
├── mesh_faces_vi.hdf5      # Face vertex indices (F, 3)
├── mesh_faces_oi.hdf5      # Per-face object ID (F,)
├── mesh_objects_sii.hdf5   # Per-object group ID (N_obj,); same group → same SII, ungrouped → -1
├── metadata_objects.csv    # Object name list
└── filter_report.json      # Only when --preprocess is used
```

### Noise Filtering: AABB Rasterization (`--preprocess`)

Designer scenes often contain stray geometry fragments outside the main room boundary (noise prims). `--preprocess` enables AABB rasterization filtering, making filter decisions **before loading any vertex data** — filtered prims never trigger mesh parsing.

#### Algorithm (three phases × two planes)

```
For each plane (XY, XZ):

Phase 1  Collect AABBs
         └─ Walk USD prim tree; for each Mesh prim call
            compute_bbox() → UsdGeom.Imageable.ComputeWorldBound()
            → world-space AABB, zero mesh data read

Phase 2  Build density grid + connected components
         └─ Project each AABB to 2D, fill the rectangle → density grid
         └─ scipy.ndimage.label(density > 0) finds connected components
         └─ Score by size × 0.5 + area × 0.3 + density × 0.2
            → highest-scoring component = main cluster (room body)

Phase 3  Per-prim voting
         └─ Compute fraction of prim AABB cells that belong to main cluster
         └─ fraction ≥ majority_threshold (default 0.5) → keep

Intersection of both planes: prim must pass XY AND XZ to be kept
```

#### Comparison with the old face-coverage approach

| | face-coverage (old) | AABB (current) |
|---|---|---|
| Data source | vertices + face indices | `compute_bbox(prim)` |
| Filter timing | after all meshes parsed | **before** parsing (no mesh load) |
| Memory for noise prims | full vertex/face data | **0** (skipped entirely) |
| Density grid memory | ~320 KB | ~320 KB |
| Extra storage per prim | 0 | 48 bytes (AABB only) |

#### `filter_report.json` format

```json
{
  "prims": [
    {"prim_name": "Floor",    "prim_path": "/World/Floor",    "kept": true},
    {"prim_name": "StrayBox", "prim_path": "/World/StrayBox", "kept": false}
  ],
  "summary": {
    "total_prims": 10, "kept_prims": 9, "removed_prims": 1,
    "removed_names": ["StrayBox"],
    "grid_resolution": 0.1, "majority_threshold": 0.5
  }
}
```

### Resume Support (`--skip-existing`)

After a batch job is interrupted, re-run with `--skip-existing` — scenes that already have `mesh_vertices.hdf5` in the output directory are skipped and recorded as `skipped`.

```bash
# First run (interrupted midway)
python scripts/usd_to_hdf5.py --batch_dir /data/usd --hdf5_dir /data/hdf5 --preprocess

# Resume: only processes unfinished scenes
python scripts/usd_to_hdf5.py --batch_dir /data/usd --hdf5_dir /data/hdf5 --preprocess --skip-existing
```

---

## Process Monitoring & AI Agent Automation

When batch-converting tens of thousands of `.max` files, 3ds Max may **hang** or **fail on individual files**. The built-in three-layer monitoring system lets AI agents (Claude Code, Codex, etc.) automatically detect and recover:

```
┌─ Layer 3: pipeline_ctl.sh ─── Agent queries/controls via JSON interface ─┐
│  Layer 2: monitor.sh ──────── Background watchdog, auto-kills hung process │
│  Layer 1: MaxScript ───────── Heartbeat file + try-catch + CSV report      │
└──────────────────────────────────────────────────────────────────────────-─┘
```

### Configuration

Monitoring parameters in `config.sh`:

```bash
MONITOR_TIMEOUT=600    # Heartbeat timeout in seconds (kill 3dsmax if stale > 10 min)
MONITOR_INTERVAL=30    # Watchdog polling interval in seconds
```

### How It Works

1. **MaxScript layer**: Writes a heartbeat file (`.heartbeat`) before each file is processed and updates it when done. Each file is wrapped in try-catch — one bad file doesn't abort the batch. Generates a per-file CSV report (`stage1_report.csv`).
2. **Watchdog layer**: `convert.sh` / `convert_obj.sh` automatically launch `monitor.sh` in the background. It checks the heartbeat every 30 seconds and `taskkill`s 3ds Max if the heartbeat goes stale, logging kills to `.kill_log`.
3. **Agent interface**: `pipeline_ctl.sh` provides JSON-output CLI for agent consumption.

### Agent Workflow

```bash
# 1. Launch conversion (background, watchdog starts automatically)
bash scripts/convert_obj.sh --stage 1 /input /output &

# 2. Poll status
bash scripts/pipeline_ctl.sh status
# Example output:
# {
#   "process_alive": true,
#   "current_file": "scene42.max",
#   "heartbeat_age_sec": 15,
#   "is_stuck": false,
#   "total_processed": 120,
#   "success": 118,
#   "failed": 2,
#   ...
# }

# 3. If is_stuck=true or process exited, kill then resume
bash scripts/pipeline_ctl.sh kill
bash scripts/pipeline_ctl.sh resume --pipeline obj --stage 1

# 4. After completion, get the report
bash scripts/pipeline_ctl.sh report
# {
#   "total": 5000,
#   "success": 4980,
#   "failed": 15,
#   "skipped": 5,
#   "timeout_kills": 3,
#   "error_files": ["bad1.max", "bad2.max", ...]
# }
```

### `pipeline_ctl.sh` Command Reference

| Command | Description | Key Options |
|---------|-------------|-------------|
| `status` | Current process state, heartbeat, progress stats | `--heartbeat <path>` `--report <path>` |
| `kill` | Force-kill 3dsmax | — |
| `resume` | Resume from interruption (processed files auto-skipped) | `--pipeline obj\|usd` `--stage 1\|2` |
| `report` | Summarize CSV report, list failed files | `--report <path>` |

### Claude Code Automation Skill

This repository includes a Claude Code skill (`.claude/skills/data-pipeline/`) that automates the entire pipeline: download → extract → Stage 1 conversion (with automatic monitoring and crash recovery) → Stage 2 conversion → verify → upload → cleanup.

After configuring `config.sh`, simply say in Claude Code:

> "Process folder 42 of part1"

Claude Code will handle all steps automatically, auto-kill-and-resume on hangs, and produce a summary report when done.

---

## Repository Structure

```
max-preprocessing-tools/
├── config.sh               # Centralized config (paths + monitoring params)
├── max2usd.ms              # MAXScript: max → usd (heartbeat + try-catch)
├── max2obj.ms              # MAXScript: max → obj (heartbeat + try-catch)
├── README.md               # Chinese documentation
├── README_en.md            # This file
├── .gitattributes          # Enforce LF line endings for .sh files
├── .claude/
│   └── skills/
│       └── data-pipeline/  # Claude Code automation skill
└── scripts/
    ├── download.sh         # Download + extract
    ├── convert.sh          # Max → USD (auto-starts watchdog)
    ├── convert_obj.sh      # Max → OBJ → HDF5 (auto-starts watchdog)
    ├── monitor.sh          # Heartbeat watchdog daemon
    ├── pipeline_ctl.sh     # Agent JSON interface (status/kill/resume/report)
    ├── obj_to_hdf5.py      # OBJ → HDF5 converter + timing report
    ├── usd_to_hdf5.py      # USD → HDF5 converter (AABB noise filtering)
    ├── usd_utils/          # USD utilities
    │   ├── prim_utils.py           # Prim parsing, compute_bbox, recursive traversal
    │   ├── filter_scene_noise.py   # AABB noise filtering
    │   ├── stage_utils.py          # Stage utilities, axis detection, coord transforms
    │   ├── split_and_merge.py      # USD scene reorganization by annotation result
    │   └── constants.py
    ├── upload.sh           # Upload data to remote
    └── clean.sh            # Clean local files
```

## FAQ

**Q: 3ds Max crashed during conversion. What do I do?**

The built-in watchdog detects hangs and terminates the process. Re-run the same command to resume from the crash point (per-file skip logic). You can also use `pipeline_ctl.sh resume`.

**Q: How do I let an AI agent manage the full conversion workflow?**

Use Claude Code with `config.sh` configured — the built-in skill handles the full pipeline automatically. Manually: after launching conversion, have the agent poll `bash scripts/pipeline_ctl.sh status` periodically and make decisions based on `is_stuck` and `process_alive`.

**Q: What Python environment does OBJ→HDF5 need?**

A conda environment named `hypersim-env` with `h5py`, `numpy`, and `pandas`. The `PYTHON_CMD` variable in `config.sh` controls how it is invoked.

**Q: How do I configure a rclone remote?**

Run `rclone config` to add a remote (S3-compatible). Verify the connection with `rclone lsd your-remote:YourBucket/`.

**Q: Can I skip certain steps?**

Yes — each step runs independently. If data is already local, skip the download step. If OBJ files are already exported, run `--stage 2` directly.

**Q: Does the HDF5 stage skip already-converted outputs?**

USD→HDF5 **overwrites** by default. Add `--skip-existing` to skip scenes where `mesh_vertices.hdf5` already exists in the output directory — useful for resuming after interruption.

**Q: Does `--preprocess` significantly increase conversion time?**

No. AABB filtering runs at the USD runtime layer and does not trigger lazy-loading of mesh vertex data. For scenes with thousands of prims, the overhead is typically in the millisecond range, and skipping noise prim parsing often reduces total conversion time.

**Q: What if noise filtering accidentally removes valid prims?**

Adjust `--grid-resolution` (default 0.1 m; try 0.5 for coarser filtering) or `--majority-threshold` (default 0.5; lower it to reduce false removals). Every run writes a `filter_report.json` to the output directory showing the keep/remove decision for each prim.

**Q: Does the conversion script skip already-exported files?**

Yes — the Max export stage checks per-file whether the output (`.obj` / `.usd`) already exists and skips it if so. Restarting after a crash only processes unfinished files.
