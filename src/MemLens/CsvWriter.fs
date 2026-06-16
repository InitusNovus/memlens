module MemLens.CsvWriter

open System
open System.IO
open MemLens.Types

// ── CSV header ──

let private header =
    [ "timestamp"
      "total_gb"
      "used_gb"
      "available_gb"
      "used_pct"
      "commit_total_gb"
      "commit_limit_gb"
      "commit_pct"
      "pagefile_used_gb"
      "pagefile_total_gb"
      "pagefile_pct"
      "hard_faults_per_sec"
      "memory_compression_gb"
      "top_processes" ]
    |> String.concat ","

// ── Format one sample as CSV line ──

let private formatProcesses (procs: ProcessInfo list) : string =
    procs
    |> List.map (fun p -> $"%s{p.Name}=%.1f{p.WorkingSetMb}=%.1f{p.CommitMb}")
    |> String.concat "|"

let formatSample (sample: RamSample) : string =
    let ts = sample.Timestamp.ToString("yyyy-MM-dd HH:mm:ss")
    let procs = formatProcesses sample.TopProcesses

    $"%s{ts},%.2f{sample.TotalGB},%.2f{sample.UsedGB},%.2f{sample.AvailableGB},%.1f{sample.UsedPct},\
%.2f{sample.CommitTotalGB},%.2f{sample.CommitLimitGB},%.1f{sample.CommitPct},\
%.2f{sample.PagefileUsedGB},%.2f{sample.PagefileTotalGB},%.1f{sample.PagefilePct},\
%.1f{sample.HardFaultsPerSec},%.2f{sample.MemoryCompressionGb},%s{procs}"

// ── File-level operations ──

let openFile (path: string) : Result<StreamWriter, MemLensError> =
    try
        let writer = new StreamWriter(path, false) // overwrite
        writer.WriteLine(header)
        writer.Flush()
        Ok writer
    with ex ->
        Error (CsvWriteError $"Cannot open '{path}': {ex.Message}")

let writeSample (writer: StreamWriter) (sample: RamSample) : Result<unit, MemLensError> =
    try
        writer.WriteLine(formatSample sample)
        writer.Flush()
        Ok ()
    with ex ->
        Error (CsvWriteError ex.Message)

let closeFile (writer: StreamWriter) : unit =
    try writer.Dispose() with _ -> ()
