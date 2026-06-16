module MemLens.Collector

open System
open System.Diagnostics
open System.Runtime.InteropServices
open System.Threading
open MemLens.Types

// ── P/Invoke: total physical RAM ──

[<DllImport("kernel32.dll", SetLastError = true)>]
extern bool GetPhysicallyInstalledSystemMemory(uint64& TotalMemoryInKilobytes)

// ── Performance counter wrapper ──

type MemoryCounters() =
    let available = new PerformanceCounter("Memory", "Available MBytes")
    let commitTotal = new PerformanceCounter("Memory", "Committed Bytes")
    let commitLimit = new PerformanceCounter("Memory", "Commit Limit")
    let pfPct = new PerformanceCounter("Paging File", "% Usage", "_Total")
    let hardFaults = new PerformanceCounter("Memory", "Pages/sec")

    // Seed: call twice — first returns 0/accumulation, second returns real value.
    do
        let seed () =
            available.NextValue() |> ignore
            commitTotal.NextValue() |> ignore
            commitLimit.NextValue() |> ignore
            pfPct.NextValue() |> ignore
            hardFaults.NextValue() |> ignore
        seed ()
        Thread.Sleep(100)
        seed ()

    // "Available MBytes" raw value is in MB → divide by 1024 for GB
    member _.AvailableGb() = float (available.NextValue()) / 1024.0

    // "Committed Bytes" / "Commit Limit" raw values are in bytes → divide by 1024³
    member _.CommitTotalGb() = float (commitTotal.NextValue()) / 1024.0 / 1024.0 / 1024.0
    member _.CommitLimitGb() = float (commitLimit.NextValue()) / 1024.0 / 1024.0 / 1024.0

    // "% Usage" raw value is already a percentage (e.g., 81.1)
    member _.PagefilePct() = float (pfPct.NextValue())

    member _.HardFaultsPerSec() = float (hardFaults.NextValue())

    interface IDisposable with
        member _.Dispose() =
            available.Dispose()
            commitTotal.Dispose()
            commitLimit.Dispose()
            pfPct.Dispose()
            hardFaults.Dispose()

// ── Top-N processes by WorkingSet ──

let getTopProcesses (count: int) : Result<ProcessInfo list, MemLensError> =
    try
        let procs =
            Process.GetProcesses()
            |> Array.choose (fun p ->
                try
                    let name = p.ProcessName
                    let wsMb = float p.WorkingSet64 / 1024.0 / 1024.0
                    let commitMb = float p.PrivateMemorySize64 / 1024.0 / 1024.0
                    p.Dispose()
                    Some { Name = name; WorkingSetMb = wsMb; CommitMb = commitMb }
                with _ ->
                    try p.Dispose() with _ -> ()
                    None)
            |> Array.sortByDescending _.WorkingSetMb
            |> Array.truncate count
            |> Array.toList

        Ok procs
    with ex ->
        Error (ProcessEnumError ex.Message)

// ── Total physical RAM ──

let getTotalPhysicalGb () : float =
    let mutable totalKb = 0UL
    if GetPhysicallyInstalledSystemMemory(&totalKb) then
        float totalKb / 1024.0 / 1024.0
    else 0.0

// ── Collect single sample ──

let collectSample (counters: MemoryCounters) (topCount: int) : Result<RamSample, MemLensError> =
    try
        let totalGb = getTotalPhysicalGb ()
        let availableGb = counters.AvailableGb()
        let usedGb = totalGb - availableGb
        let usedPct =
            if totalGb > 0.0 then (usedGb / totalGb) * 100.0 else 0.0

        let commitTotal = counters.CommitTotalGb()
        let commitLimit = counters.CommitLimitGb()
        let commitPct =
            if commitLimit > 0.0 then (commitTotal / commitLimit) * 100.0 else 0.0

        // Pagefile: total = commit_limit - physical_ram; used = total × (% Usage / 100)
        let pagefileTotal = commitLimit - totalGb
        let pfPctRaw = counters.PagefilePct()
        let pagefileUsed = pagefileTotal * pfPctRaw / 100.0
        let pagefilePct = pfPctRaw

        let hardFaults = counters.HardFaultsPerSec()

        let allProcs =
            match getTopProcesses (topCount + 1) with
            | Ok procs -> procs
            | Error _ -> []

        // Extract Memory Compression as independent metric
        let memCompressionGb =
            allProcs
            |> List.tryFind (fun p -> p.Name = "Memory Compression")
            |> Option.map (fun p -> p.WorkingSetMb / 1024.0)
            |> Option.defaultValue 0.0

        let topProcesses =
            allProcs
            |> List.filter (fun p -> p.Name <> "Memory Compression")
            |> List.truncate topCount

        Ok
            { Timestamp = DateTimeOffset.Now
              TotalGB = totalGb
              UsedGB = usedGb
              AvailableGB = availableGb
              UsedPct = usedPct
              CommitTotalGB = commitTotal
              CommitLimitGB = commitLimit
              CommitPct = commitPct
              PagefileUsedGB = pagefileUsed
              PagefileTotalGB = pagefileTotal
              PagefilePct = pagefilePct
              HardFaultsPerSec = hardFaults
              MemoryCompressionGb = memCompressionGb
              TopProcesses = topProcesses }

    with ex ->
        Error (SamplingError ex.Message)
