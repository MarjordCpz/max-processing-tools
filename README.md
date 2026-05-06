# max-preprocessing-tools

[English README →](README_en.md)

3ds Max 文件批量预处理工具集。支持三条流水线：

1. **Max → USD**：通过 Omniverse Connector 插件将 `.max` 转换为 `.usd`
2. **Max → OBJ → HDF5**：先导出 `.obj`，再转换为 Hypersim 兼容的 `.hdf5` 格式（两阶段可独立运行）
3. **USD → HDF5**：将已有 `.usd` 文件批量转为 `.hdf5`（流水线 A 的后续步骤）

配合 rclone 实现从对象存储下载、解压、转换、上传的完整流水线。

## 环境要求

- **Git Bash**（所有脚本在 Git Bash 下运行）
- **3ds Max**（已安装 NVIDIA Omniverse Connector 插件）
  - 官方文档：[Omniverse 3ds Max Connector](https://docs.omniverse.nvidia.com/connect/latest/3ds-max.html)
  - 插件下载：[NGC Catalog — omni_3ds_max_connector](https://catalog.ngc.nvidia.com/orgs/nvidia/teams/omniverse/resources/omni_3ds_max_connector?version=202.1.0)
- **rclone**（已配置远程存储，可通过 `config.sh` 修改）
- **bz.exe**（解压工具，支持 zip/rar/7z/tgz）
- **conda**（OBJ→HDF5 流水线需要 `hypersim-env` 环境，含 h5py、numpy、pandas）

## 配置

所有路径和参数集中在根目录的 `config.sh` 中：

```bash
# 本地路径
DOWNLOAD_DIR="/path/to/your/data/Downloads"
RAW_DATA_DIR="/path/to/your/data/RawData"
USD_DATA_DIR="/path/to/your/data/UsdData"

# OBJ/HDF5 流水线路径
OBJ_DATA_DIR="/path/to/your/data/ObjData"
HDF5_DATA_DIR="/path/to/your/data/Hdf5Data"

# Python (conda 环境)
PYTHON_CMD="conda run --no-banner -n hypersim-env python"

# rclone 远程配置
RCLONE_REMOTE="your-remote"
RAW_BUCKET="YourRawBucket"
BUCKET_PREFIX="your-dataset"

# 工具路径
BZ_EXE="bz.exe"
MAX_EXE="3dsmax"
```

根据实际环境修改这些路径后，所有脚本会自动使用新配置。

## 流水线 A：Max → USD

### 1. 下载+解压 (`scripts/download.sh`)

从 rclone 远程存储下载原始数据并解压。

```bash
bash scripts/download.sh
# 输入起止编号，选择是否删除压缩包
```

### 2. 转换 (`scripts/convert.sh`)

调用 3ds Max 静默模式，批量将 `.max` 转换为 `.usd`。

```bash
# 批量模式：处理 RAW_DATA_DIR 下所有子文件夹
bash scripts/convert.sh

# 直接模式：指定输入/输出路径
bash scripts/convert.sh /path/to/max/files /path/to/output
```

### 3. 上传 (`scripts/upload.sh`)

```bash
bash scripts/upload.sh
# 输入起止编号
```

### 4. 清理 (`scripts/clean.sh`)

```bash
bash scripts/clean.sh             # 清理所有
bash scripts/clean.sh --usd-only  # 只清理 USD 输出
bash scripts/clean.sh --raw-only  # 只清理原始数据和下载
```

## 流水线 B：Max → OBJ → HDF5（两阶段）

将 `.max` 文件先导出为 `.obj`，再转换为 Hypersim 格式的 `.hdf5`。两个阶段**可独立运行**，3ds Max 阶段崩溃后重新运行即可（已导出的文件夹会被跳过）。

### 阶段 1：Max → OBJ（3ds Max，可能不稳定）

```bash
bash scripts/convert_obj.sh --stage 1 \
    "/path/to/RawData/part1/42" \
    "/path/to/ObjData/part1/42"
```

- 产出：`ObjData/{场景编号}/*.obj` + `log.txt`
- 如果 Max 崩溃，重新运行同一命令——已导出的文件夹会被跳过

### 阶段 2：OBJ → HDF5（Python，稳定）

```bash
bash scripts/convert_obj.sh --stage 2 \
    "/path/to/ObjData/part1/42" \
    "/path/to/Hdf5Data/part1/42"
```

- 产出：`Hdf5Data/{场景名}/*.hdf5` + `conversion_report.csv`
- CSV 报告包含每个文件的顶点数、面数、耗时和状态

### 两阶段连续执行（向后兼容）

```bash
bash scripts/convert_obj.sh "/path/to/RawData/part1/42" "/path/to/ObjData/part1/42"
```

### 转换报告格式

阶段 2 完成后自动生成 `conversion_report.csv`：

```
obj_file,hdf5_dir,vertices,faces,duration_sec,status
/path/to/01.obj,/path/to/hdf5/01,12345,8000,2.34,success
/path/to/02.obj,/path/to/hdf5/02,0,0,0.12,error: File not found
```

## 流水线 C：USD → HDF5（Python，`usd_to_hdf5.py`）

将已转换好的 `.usd` 文件批量转为 Hypersim 兼容的 `.hdf5`，是流水线 A 的后续步骤。
与流水线 B 的阶段 2 产出格式相同，可与下游工具混用。

### 用法

```bash
# 单文件转换
python scripts/usd_to_hdf5.py --in_file scene.usd --out_dir ./output

# 批量转换（遍历目录下所有 .usd/.usda/.usdc/.usdz）
python scripts/usd_to_hdf5.py \
    --batch_dir /path/to/usd_files \
    --hdf5_dir  /path/to/hdf5_out

# 批量 + 噪声过滤 + 断点续传
python scripts/usd_to_hdf5.py \
    --batch_dir /path/to/usd_files \
    --hdf5_dir  /path/to/hdf5_out \
    --preprocess \
    --skip-existing
```

### 主要参数

| 参数 | 默认 | 说明 |
|------|------|------|
| `--in_file` | — | 单个 USD 文件路径 |
| `--out_dir` | — | 单文件模式输出目录 |
| `--batch_dir` | — | 批量模式：包含 USD 文件的目录（递归搜索） |
| `--hdf5_dir` | — | 批量模式：HDF5 输出根目录 |
| `--report` | `hdf5_dir/conversion_report.csv` | 批量计时报告路径 |
| `--preprocess` | 关 | 开启 AABB 噪声过滤（详见下节） |
| `--grid-resolution` | `0.1` | 噪声过滤网格分辨率（米） |
| `--skip-existing` | 关 | 跳过已有 `mesh_vertices.hdf5` 的输出目录（断点续传） |
| `--coord_transform` | `auto` | 坐标变换：`auto`/`none`/`y_up_to_z_up`/`z_up_to_y_up` |
| `--vertex-dtype` | `float32` | 顶点精度 |
| `--no-compress` | 关 | 禁用 HDF5 gzip 压缩 |

### 产出文件

每个场景输出目录包含：

```
{scene}/
├── mesh_vertices.hdf5      # 顶点坐标 (V, 3)
├── mesh_faces_vi.hdf5      # 面顶点索引 (F, 3)
├── mesh_faces_oi.hdf5      # 每面所属物体 ID (F,)
├── mesh_objects_sii.hdf5   # 物体所属分组 ID (N_obj,)，同组同 SII，无组为 -1
├── metadata_objects.csv    # 物体名列表
└── filter_report.json      # 仅在 --preprocess 时生成，见下节
```

### 噪声过滤：AABB 栅格化（`--preprocess`）

设计师场景中常包含游离在房间外部的碎片几何体（噪声 prim）。`--preprocess` 开启 AABB 栅格化过滤，**在加载任何顶点数据之前**完成过滤决策，被过滤的 prim 完全不触发 mesh 解析。

#### 算法流程（三阶段 × 两平面）

```
对每个平面 (XY, XZ)：

阶段 1  收集 AABB
        └─ 遍历 USD prim 树，对每个 Mesh prim 调用
           compute_bbox() → UsdGeom.Imageable.ComputeWorldBound()
           得到世界空间 AABB，零 mesh 数据读取

阶段 2  构建密度网格 + 连通分量
        └─ 将每个 AABB 投影到 2D，填充对应矩形区域 → density grid
        └─ scipy.ndimage.label(density > 0) 找连通分量
        └─ 按 size × 0.5 + area × 0.3 + density × 0.2 加权评分
           → 得分最高的连通分量 = 主簇（房间主体）

阶段 3  逐 prim 投票
        └─ 计算该 prim 的 AABB 覆盖格子中属于主簇的比例
        └─ 比例 ≥ majority_threshold (默认 0.5) → 保留

两平面取交集：prim 需同时通过 XY 和 XZ 才保留
```

#### `filter_report.json` 格式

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

### 断点续传（`--skip-existing`）

```bash
# 第一次运行（中途中断）
python scripts/usd_to_hdf5.py --batch_dir /data/usd --hdf5_dir /data/hdf5 --preprocess

# 断点续传：只处理未完成的场景
python scripts/usd_to_hdf5.py --batch_dir /data/usd --hdf5_dir /data/hdf5 --preprocess --skip-existing
```

---

## 进程监控与 AI Agent 自动化

批量转换上万个 `.max` 文件时，3dsmax 可能**卡死**或**个别文件打不开**。内置的三层监控机制让 AI Agent（Claude Code、Codex 等）能自动检测并恢复：

```
┌─ Layer 3: pipeline_ctl.sh ─── Agent 通过 JSON 接口查询/控制 ─┐
│  Layer 2: monitor.sh ──────── 后台守护，自动杀死卡死进程      │
│  Layer 1: MaxScript ───────── 心跳文件 + try-catch + CSV 报告 │
└───────────────────────────────────────────────────────────────┘
```

### 配置

`config.sh` 中的监控参数：

```bash
MONITOR_TIMEOUT=600    # 心跳超时秒数（超过则判定卡死，默认 10 分钟）
MONITOR_INTERVAL=30    # 守护进程轮询间隔秒数
```

### Agent 使用流程

```bash
# 1. 启动转换（后台运行，watchdog 自动启动）
bash scripts/convert_obj.sh --stage 1 /input /output &

# 2. 轮询状态
bash scripts/pipeline_ctl.sh status
# 输出示例：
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

# 3. 如果 is_stuck=true 或进程已退出，先杀进程再恢复
bash scripts/pipeline_ctl.sh kill
bash scripts/pipeline_ctl.sh resume --pipeline obj --stage 1

# 4. 全部完成后查看报告
bash scripts/pipeline_ctl.sh report
```

### Claude Code 自动化 Skill

本仓库包含一个 Claude Code skill（`.claude/skills/data-pipeline/`），可让 Claude Code 自动完成整个流水线：下载 → 解压 → Stage 1 转换（含自动监控与崩溃恢复）→ Stage 2 转换 → 验证 → 上传 → 清理。

在配置好 `config.sh` 后，只需在 Claude Code 中说：

> "帮我处理 part1 的第 42 号文件夹"

Claude Code 会自动完成所有步骤，遇到卡死会自动 kill + resume，完成后给出汇总报告。

---

## 目录结构

```
max-preprocessing-tools/
├── config.sh               # 集中配置（路径 + 监控参数）
├── max2usd.ms              # MAXScript: max → usd（含心跳/try-catch）
├── max2obj.ms              # MAXScript: max → obj（含心跳/try-catch）
├── README.md
├── README_en.md
├── .gitattributes          # 确保 .sh 使用 LF 换行
├── .claude/
│   └── skills/
│       └── data-pipeline/  # Claude Code 自动化 skill
└── scripts/
    ├── download.sh         # 下载+解压
    ├── convert.sh          # Max → USD（自带 watchdog）
    ├── convert_obj.sh      # Max → OBJ → HDF5（自带 watchdog）
    ├── monitor.sh          # 心跳监控守护进程
    ├── pipeline_ctl.sh     # Agent JSON 接口（status/kill/resume/report）
    ├── obj_to_hdf5.py      # OBJ → HDF5 转换 + 计时报告
    ├── usd_to_hdf5.py      # USD → HDF5 转换（含 AABB 噪声过滤）
    ├── usd_utils/          # USD 工具包
    │   ├── prim_utils.py       # prim 解析、compute_bbox、递归遍历
    │   ├── filter_scene_noise.py  # AABB 噪声过滤
    │   ├── stage_utils.py
    │   ├── split_and_merge.py  # USD 场景重组（按标注结果）
    │   └── constants.py
    ├── upload.sh           # 上传数据
    └── clean.sh            # 清理本地文件
```

## 常见问题

**Q: 3ds Max 转换时崩溃怎么办？**

内置 watchdog 会自动检测卡死并终止进程。重新运行同一命令即可从断点继续（per-file skip）。也可以用 `pipeline_ctl.sh resume` 恢复。

**Q: 如何让 AI Agent 自动管理整个转换流程？**

使用 Claude Code 并配置好 `config.sh`，内置 skill 会自动处理完整流水线。手动方式：Agent 启动转换后定期调用 `bash scripts/pipeline_ctl.sh status` 获取 JSON 状态，根据 `is_stuck`、`process_alive` 字段决策。

**Q: OBJ→HDF5 需要什么 Python 环境？**

需要 conda 环境 `hypersim-env`，包含 `h5py`、`numpy`、`pandas`。`config.sh` 中的 `PYTHON_CMD` 控制调用方式。

**Q: rclone 远程如何配置？**

运行 `rclone config` 添加远程存储（S3 兼容）。配置完成后通过 `rclone lsd your-remote:YourBucket/` 验证连接。

**Q: 可以跳过某些步骤吗？**

可以。每个步骤独立运行。例如数据已在本地，可直接运行转换；OBJ 已导出，可直接运行 `--stage 2`。

**Q: HDF5 转换阶段会跳过已有结果吗？**

USD→HDF5 默认**覆盖**已有文件。加 `--skip-existing` 后，输出目录已含 `mesh_vertices.hdf5` 的场景会被跳过，适合断点续传。

**Q: `--preprocess` 会显著增加转换时间吗？**

不会。AABB 过滤在 USD runtime 层计算，不触发 mesh 顶点的懒加载。对含几千个 prim 的场景，额外开销通常在毫秒级，而跳过噪声 prim 的解析反而能减少总时间。

**Q: 噪声过滤误删了正常的 prim 怎么办？**

调整 `--grid-resolution`（默认 0.1 米，可改大如 0.5）或 `--majority-threshold`（默认 0.5，调低可减少误删）。每次运行会在输出目录写 `filter_report.json`，可查看每个 prim 的保留/删除决策。

**Q: 转换脚本会跳过已有结果吗？**

Max 导出阶段按**单个文件**检查是否已存在（`.obj` / `.usd`），已存在的文件会跳过。这意味着崩溃后重启只会处理未完成的文件。
