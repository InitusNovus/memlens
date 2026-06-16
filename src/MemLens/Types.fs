module MemLens.Types

open System

// ── Process info ──

type ProcessInfo =
    { Name: string
      WorkingSetMb: float
      CommitMb: float }

// ── One sample row (maps to CSV columns) ──

type RamSample =
    { Timestamp: DateTimeOffset
      TotalGB: float
      UsedGB: float
      AvailableGB: float
      UsedPct: float
      CommitTotalGB: float
      CommitLimitGB: float
      CommitPct: float
      PagefileUsedGB: float
      PagefileTotalGB: float
      PagefilePct: float
      HardFaultsPerSec: float
      MemoryCompressionGb: float
      TopProcesses: ProcessInfo list }

// ── CLI configuration ──

type Config =
    { IntervalSec: int
      OutputPath: string
      TopCount: int
      DurationSec: int option }

module Config =
    let defaultConfig =
        let dateStr = DateTime.Now.ToString("yyyyMMdd-HHmmss")
        { IntervalSec = 30
          OutputPath = $"./memlens-{dateStr}.csv"
          TopCount = 15
          DurationSec = None }

// ── Exit codes ──

type ExitCode =
    | CleanShutdown = 0
    | FatalError = 1
    | PartialData = 2

// ── Error type ──

type MemLensError =
    | InvalidArgs of string
    | CounterReadError of string
    | ProcessEnumError of string
    | CsvWriteError of string
    | SamplingError of string

    member this.Message =
        match this with
        | InvalidArgs msg -> msg
        | CounterReadError msg -> msg
        | ProcessEnumError msg -> msg
        | CsvWriteError msg -> msg
        | SamplingError msg -> msg
