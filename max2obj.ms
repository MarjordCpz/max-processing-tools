-- ==========================================================================
-- max2obj.ms - Batch export .max files to OBJ format
--
-- Exports Y-up OBJ (standard OBJ convention, with Y/Z flip).
-- Stage 2 (obj_to_hdf5.py) converts Y-up -> Z-up for scene_annotation_tool.
-- Supports batch/direct mode via environment variables.
-- Callable via: 3dsmax -silent -mi -u MAXScript max2obj.ms
--
-- Features:
--   - try-catch per file (one bad file won't kill the batch)
--   - Heartbeat file for external watchdog monitoring
--   - CSV report (stage1_report.csv) with per-file status
--   - Per-file skip logic (resumes from where it left off)
--
-- Environment variables:
--   MAX2OBJ_MODE            "batch" (default) or "direct"
--   MAX2OBJ_RAW_DATA_DIR    Source folder root (batch mode)
--   MAX2OBJ_OBJ_DATA_DIR    Output folder root (batch mode)
--   MAX2OBJ_INPUT_DIR       Single input folder (direct mode)
--   MAX2OBJ_OUTPUT_DIR      Single output folder (direct mode)
--   MAX2OBJ_HEARTBEAT_FILE  Heartbeat file path (optional, for monitoring)
--   MAX2OBJ_REPORT_FILE     CSV report file path (optional, for monitoring)
-- ==========================================================================

-- Function: Recursively find all .max files in a folder
fn findAllMaxFiles folder collectedFiles = (
    for f in getFiles (folder + "\\*.*") do (
        if (getFilenameType f == ".max") do (
            append collectedFiles f
        )
    )
    for d in getDirectories (folder + "\\*") do (
        findAllMaxFiles d collectedFiles
    )
)

-- Function: Configure OBJ exporter via INI settings
-- Key: FlipYZAxis=1 exports Y-up OBJ (standard convention; stage 2 converts to Z-up)
fn configureObjExporter = (
    local iniFile = (getDir #plugcfg) + "\\ObjExport.ini"
    setINISetting iniFile "Geometry" "FlipYZAxis" "1"       -- Flip Y/Z: export as Y-up (standard OBJ convention)
    setINISetting iniFile "Geometry" "Faces" "1"            -- Triangulate faces
    setINISetting iniFile "Geometry" "Normals" "1"          -- Export normals
    setINISetting iniFile "Geometry" "TextureCoords" "1"    -- Export UV coordinates
    setINISetting iniFile "Geometry" "Materials" "1"        -- Export .mtl file
    setINISetting iniFile "Geometry" "SmoothGroup" "0"      -- No smoothing groups
    setINISetting iniFile "Geometry" "OptimizeVtx" "1"      -- Optimize vertices
)

-- Function: Write heartbeat file for external watchdog monitoring
-- Format: timestamp_ms|file_path|status
fn writeHeartbeat heartbeatFile currentFile status = (
    local ts = (dotnetclass "System.DateTimeOffset").Now.ToUnixTimeMilliseconds()
    local stream = openFile heartbeatFile mode:"w"
    format "%|%|%\n" ts currentFile status to:stream
    close stream
)

-- Function: Get the topmost group head name for an object
-- Walks the .parent chain upward, returns the topmost group head's name (or "" if ungrouped)
fn getTopGroupName obj = (
    local current = obj
    local topGroup = undefined
    while current.parent != undefined do (
        if isGroupHead current.parent then topGroup = current.parent
        current = current.parent
    )
    if topGroup != undefined then topGroup.name else ""
)

-- Function: Export group info CSV (object_name -> group_name)
fn exportGroupInfo geoObjects outCsvPath = (
    local stream = openFile outCsvPath mode:"w"
    format "object_name,group_name\n" to:stream
    for obj in geoObjects do (
        format "%,%\n" obj.name (getTopGroupName obj) to:stream
    )
    close stream
)

-- Function: Safely export a single .max file to OBJ
-- Wraps the entire load+export in try-catch so one bad file doesn't kill the batch.
-- Writes heartbeat before/after, and appends a line to the CSV report stream.
fn exportSceneToObjSafe maxFile outObj logFile heartbeatFile reportStream = (
    local startTime = timestamp()
    writeHeartbeat heartbeatFile maxFile "processing"

    local status = "error"
    local errMsg = ""

    try (
        resetMaxFile #noPrompt
        setVRaySilentMode()
        loadMaxFile maxFile quiet:true useFileUnits:true

        configureObjExporter()

        clearSelection()
        select (for o in geometry collect o)

        -- Export group info CSV (before convertTo may alter parent hierarchy)
        local groupCsvPath = (getFilenamePath outObj) + (getFilenameFile outObj) + "_group_info.csv"
        exportGroupInfo selection groupCsvPath

        for obj in selection do (
            if canConvertTo obj Editable_Mesh then
                convertTo obj Editable_Mesh
        )

        if selection.count > 0 then (
            local ret = exportFile outObj #noPrompt selectedOnly:true
            if ret then (
                status = "success"
            ) else (
                errMsg = "exportFile returned false"
            )
        ) else (
            status = "skip_no_geometry"
            errMsg = "No geometry found"
            format "[SKIP] No geometry found in: %\n" maxFile
        )
    ) catch (
        errMsg = (getCurrentException())
        format "[ERROR] %: %\n" maxFile errMsg
        try (resetMaxFile #noPrompt) catch ()
    )

    local duration = (timestamp() - startTime) / 1000.0
    writeHeartbeat heartbeatFile maxFile status

    -- Write to per-folder log file
    local logStream = openFile logFile mode:"a"
    format "% -> %: % seconds (status=%)\n" maxFile outObj duration status to:logStream
    close logStream

    -- Write CSV report line (sanitize commas in error message)
    local safeErr = substituteString errMsg "," ";"
    format "%,%,%,%,%\n" maxFile outObj status duration safeErr to:reportStream

    status
)

-- Function: Process a folder of .max files -> OBJ output
-- Uses per-file skip: if the output .obj already exists, skip that file.
fn convertFolderToObj folderPath outputFolder logFile heartbeatFile reportStream = (
    local fileCounter = 1

    -- Helper: process a batch of max files into a numbered output subfolder
    fn processMaxFiles maxFiles outputFolder fileCounter logFile heartbeatFile reportStream = (
        local safeFolderName = formattedPrint fileCounter format:"04d"
        local outSubFolder = outputFolder + "\\" + safeFolderName
        makeDir outSubFolder
        for f in maxFiles do (
            local maxname = getFilenameFile f
            local outObj = outSubFolder + "\\" + maxname + ".obj"
            if doesFileExist outObj then (
                format "[SKIP] % already exists\n" outObj
            ) else (
                format "[EXPORT] % -> %\n" f outObj
                exportSceneToObjSafe f outObj logFile heartbeatFile reportStream
            )
        )
    )

    -- First: check for .max files directly in folderPath (flat folder / direct mode)
    local rootMaxFiles = #()
    for f in getFiles (folderPath + "\\*.*") do (
        if (getFilenameType f == ".max") do (
            append rootMaxFiles f
        )
    )
    if rootMaxFiles.count > 0 do (
        processMaxFiles rootMaxFiles outputFolder fileCounter logFile heartbeatFile reportStream
        fileCounter += 1
    )

    -- Then: process each subfolder
    local subFolders = getDirectories (folderPath + "\\*")
    for subFolder in subFolders do (
        local maxFiles = #()
        findAllMaxFiles subFolder maxFiles

        if maxFiles.count > 0 do (
            processMaxFiles maxFiles outputFolder fileCounter logFile heartbeatFile reportStream
            fileCounter += 1
        )
    )
)

-- Helper: extract last folder name from a path
fn getLastFolderName path = (
    local modifiedPath = if (substring path (path.count) 1) != "\\" then path + "\\" else path
    local pathParts = filterstring modifiedPath "\\"
    for i = pathParts.count to 1 by -1 do (
        if pathParts[i] != "" then return pathParts[i]
    )
    return undefined
)

-- ==========================================================================
-- Helper: read environment variable via .NET (works in all 3ds Max versions)
-- ==========================================================================
fn getEnvVar varName = (
    local envClass = dotnetclass "System.Environment"
    envClass.GetEnvironmentVariable varName
)

-- ==========================================================================
-- Entry point: Read environment variables and dispatch batch/direct mode
-- ==========================================================================

convert_mode = getEnvVar "MAX2OBJ_MODE"
if convert_mode == undefined or convert_mode == "" do (
    convert_mode = "batch"
)

if convert_mode == "direct" then (
    -- Direct mode: convert a single input folder to a single output folder
    local input_dir = getEnvVar "MAX2OBJ_INPUT_DIR"
    local output_dir = getEnvVar "MAX2OBJ_OUTPUT_DIR"
    if input_dir == undefined or input_dir == "" or output_dir == undefined or output_dir == "" do (
        print "Error: MAX2OBJ_INPUT_DIR and MAX2OBJ_OUTPUT_DIR must be set in direct mode."
        return undefined
    )
    if (substring output_dir output_dir.count 1) != "\\" do (
        output_dir = output_dir + "\\"
    )
    local log_file = output_dir + "log.txt"

    -- Heartbeat and report paths (env var override or default to output dir)
    local heartbeat_file = output_dir + ".heartbeat"
    local hb_env = getEnvVar "MAX2OBJ_HEARTBEAT_FILE"
    if hb_env != undefined and hb_env != "" do heartbeat_file = hb_env

    local report_file = output_dir + "stage1_report.csv"
    local rpt_env = getEnvVar "MAX2OBJ_REPORT_FILE"
    if rpt_env != undefined and rpt_env != "" do report_file = rpt_env

    local reportStream = openFile report_file mode:"w"
    format "file,output,status,duration_sec,error\n" to:reportStream

    print ("Direct mode: " + input_dir + " -> " + output_dir)
    convertFolderToObj input_dir output_dir log_file heartbeat_file reportStream

    close reportStream
    format "[DONE] Report written to: %\n" report_file
) else (
    -- Batch mode: process all folders under RAW_DATA_DIR
    local folder_root_path = getEnvVar "MAX2OBJ_RAW_DATA_DIR"
    if folder_root_path == undefined or folder_root_path == "" do (
        folder_root_path = "E:\\Znzmo\\RawData"
    )
    local output_root_folder = getEnvVar "MAX2OBJ_OBJ_DATA_DIR"
    if output_root_folder == undefined or output_root_folder == "" do (
        output_root_folder = "E:\\Znzmo\\ObjData\\"
    )
    if (substring output_root_folder output_root_folder.count 1) != "\\" do (
        output_root_folder = output_root_folder + "\\"
    )

    -- Heartbeat and report paths (env var override or default to output root)
    local heartbeat_file = output_root_folder + ".heartbeat"
    local hb_env = getEnvVar "MAX2OBJ_HEARTBEAT_FILE"
    if hb_env != undefined and hb_env != "" do heartbeat_file = hb_env

    local report_file = output_root_folder + "stage1_report.csv"
    local rpt_env = getEnvVar "MAX2OBJ_REPORT_FILE"
    if rpt_env != undefined and rpt_env != "" do report_file = rpt_env

    local reportStream = openFile report_file mode:"w"
    format "file,output,status,duration_sec,error\n" to:reportStream

    local sub_folders = getDirectories (folder_root_path + "\\*")
    format "Found % scene folders to process.\n" sub_folders.count

    for sub_folder in sub_folders do (
        local index = getLastFolderName sub_folder
        local output_folder = output_root_folder + index + "_obj"
        print output_folder
        local log_file = output_folder + "\\log.txt"
        convertFolderToObj sub_folder output_folder log_file heartbeat_file reportStream
    )

    close reportStream
    format "[DONE] Report written to: %\n" report_file
)
