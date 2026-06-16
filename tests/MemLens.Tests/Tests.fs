module MemLens.Tests

open Xunit
open MemLens.Types
open MemLens.Collector
open MemLens.CsvWriter

// ── Types ──

[<Fact>]
let ``Config default values match SPEC`` () =
    let cfg = Config.defaultConfig
    Assert.Equal(30, cfg.IntervalSec)
    Assert.Equal(15, cfg.TopCount)
    Assert.True(cfg.DurationSec.IsNone)
    Assert.StartsWith("./memlens-", cfg.OutputPath)

// ── CSV formatting ──

[<Fact>]
let ``formatSample produces valid CSV line`` () =
    let sample : RamSample =
        { Timestamp = System.DateTimeOffset(2025, 1, 15, 14, 30, 0, System.TimeSpan.FromHours(9))
          TotalGB = 32.0
          UsedGB = 24.5
          AvailableGB = 7.5
          UsedPct = 76.6
          CommitTotalGB = 40.0
          CommitLimitGB = 48.0
          CommitPct = 83.3
          PagefileUsedGB = 4.0
          PagefileTotalGB = 8.0
          PagefilePct = 50.0
          HardFaultsPerSec = 12.0
          MemoryCompressionGb = 5.2
          TopProcesses =
            [ { Name = "chrome"; WorkingSetMb = 2048.0; CommitMb = 3200.0 }
              { Name = "devenv"; WorkingSetMb = 1024.0; CommitMb = 1500.0 } ] }

    let line = formatSample sample

    Assert.StartsWith("2025-01-15 14:30:00", line)
    Assert.Contains("chrome=2048.0=3200.0|devenv=1024.0=1500.0", line)
    Assert.Contains("32.00", line)
    Assert.Contains("24.50", line)

[<Fact>]
let ``formatSample handles empty process list`` () =
    let sample : RamSample =
        { Timestamp = System.DateTimeOffset.Now
          TotalGB = 16.0; UsedGB = 8.0; AvailableGB = 8.0; UsedPct = 50.0
          CommitTotalGB = 10.0; CommitLimitGB = 20.0; CommitPct = 50.0
          PagefileUsedGB = 0.0; PagefileTotalGB = 4.0; PagefilePct = 0.0
          HardFaultsPerSec = 0.0
          MemoryCompressionGb = 0.0
          TopProcesses = [] }

    let line = formatSample sample
    // Should still be valid — last column empty
    Assert.EndsWith(",", line)

// ── Config parsing ──

[<Fact>]
let ``parseArgs -h shows help`` () =
    let result = MemLens.Program.parseArgs [| "record"; "-h" |]
    match result with
    | Ok cfg -> Assert.Equal(30, cfg.IntervalSec)
    | Error _ -> Assert.True(false, "Expected Ok")
