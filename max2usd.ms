-- ==========================================================================
-- max2usd.ms - Batch export .max files to USD format via Omniverse Connector
--
-- Features:
--   - try-catch per file (one bad file won't kill the batch)
--   - Heartbeat file for external watchdog monitoring
--   - CSV report (stage1_report.csv) with per-file status
--   - Per-file skip logic (resumes from where it left off)
--
-- Environment variables:
--   MAX2USD_MODE             "batch" (default) or "direct"
--   MAX2USD_RAW_DATA_DIR     Source folder root (batch mode)
--   MAX2USD_USD_DATA_DIR     Output folder root (batch mode)
--   MAX2USD_INPUT_DIR        Single input folder (direct mode)
--   MAX2USD_OUTPUT_DIR       Single output folder (direct mode)
--   MAX2USD_HEARTBEAT_FILE   Heartbeat file path (optional, for monitoring)
--   MAX2USD_REPORT_FILE      CSV report file path (optional, for monitoring)
-- ==========================================================================

-- Function to find all MAX files in the given folder and its subfolders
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

-- Function: Write heartbeat file for external watchdog monitoring
-- Format: timestamp_ms|file_path|status
fn writeHeartbeat heartbeatFile currentFile status = (
    local ts = (dotnetclass "System.DateTimeOffset").Now.ToUnixTimeMilliseconds()
    local stream = openFile heartbeatFile mode:"w"
    format "%|%|%\n" ts currentFile status to:stream
    close stream
)

-- ==========================================================================
-- Helper: read environment variable via .NET (works in all 3ds Max versions)
-- ==========================================================================
fn getEnvVar varName = (
    local envClass = dotnetclass "System.Environment"
    envClass.GetEnvironmentVariable varName
)

-- Function to safely export a MAX file to USD (with try-catch, heartbeat, CSV report)
fn exportMaxToUsdSafe maxFile usdFile logFile heartbeatFile reportStream = (
    local startTime = timestamp()
    writeHeartbeat heartbeatFile maxFile "processing"

    local status = "error"
    local errMsg = ""

    try (
        resetMaxFile #noPrompt
        setVRaySilentMode()
        nvomniverse.EnableMessageBox = false
        loadMaxFile maxFile quiet:true useFileUnits:true
        nvomniverse.SetOptionVar "enable_split_files" "false"
        nvomniverse.EnableMessageBox = false
        nvomniverse.SetOptionVar "verbose_log" "false"
        nvomniverse.SetOptionVar "echo_feedback" "false"
        nvOmniverse.SetOptionVar "enable_renaming" "true"
        nvOmniverse.SetOptionVar "use_igame" "true"
        nvomniverse.SetOptionVar "export_dest_mdl_template_path" "/Materials"
        nvomniverse.SetOptionVar "omni_fileoutput_textures_path" "/Materials/${material}"
        nvOmniverse.SetOptionVar "selection_mode" "1"
        nvOmniverse.SetOptionVar "include_mdl" "true"
        nvOmniverse.SetOptionVar "include_usd_preview_surface" "false"
        nvOmniverse.SetOptionVar "include_camera" "true"
        nvOmniverse.SetOptionVar "include_light" "true"
        nvOmniverse.SetOptionVar "export_instances"  "false"
        nvOmniverse.SetOptionVar "mdl_copy_option" "1"
        nvOmniverse.CreateURL usdFile
        #noPrompt
        status = "success"
    ) catch (
        errMsg = (getCurrentException())
        format "[ERROR] %: %\n" maxFile errMsg
        try (resetMaxFile #noPrompt) catch ()
    )

    local duration = (timestamp() - startTime) / 1000.0
    writeHeartbeat heartbeatFile maxFile status

    -- Write to per-folder log file
    local logStream = openFile logFile mode:"a"
    format "% to USD: % seconds (status=%)\n" maxFile duration status to:logStream
    close logStream

    -- Write CSV report line (sanitize commas in error message)
    local safeErr = substituteString errMsg "," ";"
    format "%,%,%,%,%\n" maxFile usdFile status duration safeErr to:reportStream

    status
)

-- Function: Process a folder of .max files -> USD output
-- Uses per-file skip: if the output .usd already exists, skip that file.
fn convertFolderToUsd folderPath outputFolder logFile heartbeatFile reportStream = (
    local fileCounter = 1

    -- Helper: process a batch of max files into a numbered output subfolder
    fn processMaxFiles maxFiles outputFolder fileCounter logFile heartbeatFile reportStream = (
        local safeFolderName = formattedPrint fileCounter format:"04d"
        local outSubFolder = outputFolder + "\\" + safeFolderName
        makeDir outSubFolder
        for f in maxFiles do (
            local maxname = getFilenameFile f
            local usdFile = outSubFolder + "\\" + maxname + ".usd"
            if doesFileExist usdFile then (
                format "[SKIP] % already exists\n" usdFile
            ) else (
                format "[EXPORT] % -> %\n" f usdFile
                exportMaxToUsdSafe f usdFile logFile heartbeatFile reportStream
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
-- Entry point: Read environment variables and dispatch batch/direct mode
-- ==========================================================================

convert_mode = getEnvVar "MAX2USD_MODE"
if convert_mode == undefined or convert_mode == "" do (
    convert_mode = "batch"
)

if convert_mode == "direct" then (
    -- Direct mode: convert a single input folder to a single output folder
    local input_dir = getEnvVar "MAX2USD_INPUT_DIR"
    local output_dir = getEnvVar "MAX2USD_OUTPUT_DIR"
    if input_dir == undefined or input_dir == "" or output_dir == undefined or output_dir == "" do (
        print "Error: MAX2USD_INPUT_DIR and MAX2USD_OUTPUT_DIR must be set in direct mode."
        return undefined
    )
    if (substring output_dir output_dir.count 1) != "\\" do (
        output_dir = output_dir + "\\"
    )
    local log_file = output_dir + "log.txt"

    -- Heartbeat and report paths (env var override or default to output dir)
    local heartbeat_file = output_dir + ".heartbeat"
    local hb_env = getEnvVar "MAX2USD_HEARTBEAT_FILE"
    if hb_env != undefined and hb_env != "" do heartbeat_file = hb_env

    local report_file = output_dir + "stage1_report.csv"
    local rpt_env = getEnvVar "MAX2USD_REPORT_FILE"
    if rpt_env != undefined and rpt_env != "" do report_file = rpt_env

    local reportStream = openFile report_file mode:"w"
    format "file,output,status,duration_sec,error\n" to:reportStream

    print ("Direct mode: " + input_dir + " -> " + output_dir)
    convertFolderToUsd input_dir output_dir log_file heartbeat_file reportStream

    close reportStream
    format "[DONE] Report written to: %\n" report_file
) else (
    -- Batch mode: process all numbered folders under RAW_DATA_DIR
    local folder_root_path = getEnvVar "MAX2USD_RAW_DATA_DIR"
    if folder_root_path == undefined or folder_root_path == "" do (
        folder_root_path = "E:\\Znzmo\\RawData"
    )
    local output_root_folder = getEnvVar "MAX2USD_USD_DATA_DIR"
    if output_root_folder == undefined or output_root_folder == "" do (
        output_root_folder = "E:\\Znzmo\\UsdData\\"
    )
    if (substring output_root_folder output_root_folder.count 1) != "\\" do (
        output_root_folder = output_root_folder + "\\"
    )

    -- Heartbeat and report paths (env var override or default to output root)
    local heartbeat_file = output_root_folder + ".heartbeat"
    local hb_env = getEnvVar "MAX2USD_HEARTBEAT_FILE"
    if hb_env != undefined and hb_env != "" do heartbeat_file = hb_env

    local report_file = output_root_folder + "stage1_report.csv"
    local rpt_env = getEnvVar "MAX2USD_REPORT_FILE"
    if rpt_env != undefined and rpt_env != "" do report_file = rpt_env

    local reportStream = openFile report_file mode:"w"
    format "file,output,status,duration_sec,error\n" to:reportStream

    local sub_folders = getDirectories (folder_root_path + "\\*")
    for sub_folder in sub_folders do (
        local index = getLastFolderName sub_folder
        local output_folder = output_root_folder + index + "_usd"
        print output_folder
        local log_file = output_folder + "\\log.txt"
        convertFolderToUsd sub_folder output_folder log_file heartbeat_file reportStream
    )

    close reportStream
    format "[DONE] Report written to: %\n" report_file
)
