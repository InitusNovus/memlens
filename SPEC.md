# memlens — SPEC

> Memory lens — Windows RAM usage monitor & evidence collector

## Purpose

Collect real-time RAM usage data on a Windows developer workstation to build
an evidence-based justification for a RAM upgrade request.

**Target environment**: A single Windows + WSL2 developer workstation running:

- OpenCode servers × 5–6 (each consumes significant memory)
- Hermes agent instances × multiple (concurrent)
- KiCad (PCB design, schematic + board + datasheets)
- Chrome with 100–200+ tabs (including PDF datasheets)
- General development tools (IDE, terminal, build tools)

**Goal**: Produce a CSV-based time-series record that clearly shows:

1. How close the machine gets to exhausting physical RAM during a typical workday
2. Which processes are the biggest memory consumers
3. Whether the system is swapping (hard page faults) — direct evidence of RAM shortage
4. How commit charge (physical + page file) compares to the commit limit

## Requirements

### Core: CLI recorder

- **Non-interactive** CLI — no TUI, no prompts, no user input during execution
- **LLM-agent-friendly** — an LLM agent (Hermes, OpenCode, etc.) should be able to
  start/stop/query the tool via simple shell commands with predictable exit codes
- **Primary output**: CSV file (one row per sample interval)
- **Configurable sample interval** via CLI flag (default: 30 seconds)
- **Configurable output path** via CLI flag
- **Configurable top-N processes** to record per sample (default: 15)
- **Clean shutdown** on SIGINT/SIGTERM — flush pending data, close file
- **Self-contained** — no external dependencies beyond the OS / standard library
  (PowerShell, Python, or compiled binary are all acceptable; language TBD)

### CSV columns

Each row MUST include:

| Column | Description |
|--------|-------------|
| `timestamp` | ISO 8601 local time (`yyyy-MM-dd HH:mm:ss`) |
| `total_gb` | Total physical RAM (GB) |
| `used_gb` | Used physical RAM (GB) |
| `available_gb` | Available physical RAM (GB) |
| `used_pct` | Used physical RAM (%) |
| `commit_total_gb` | System commit charge — total committed bytes (GB) |
| `commit_limit_gb` | System commit limit (physical + page file) (GB) |
| `commit_pct` | Commit charge as % of limit |
| `pagefile_used_gb` | Page file current usage (GB) |
| `pagefile_total_gb` | Page file allocated size (GB) |
| `pagefile_pct` | Page file usage (%) |
| `hard_faults_per_sec` | Memory Pages/sec counter (hard page faults = swapping) |
| `top_processes` | Pipe-delimited list: `name=MB\|name=MB\|...` sorted by WorkingSet desc |

### CLI interface (proposed)

```
memlens record [options]

Options:
  -i, --interval <seconds>    Sample interval (default: 30)
  -o, --output <path>         CSV output path (default: ./memlens-<date>.csv)
  -n, --top <count>           Number of top processes per sample (default: 15)
  -d, --duration <seconds>    Stop after N seconds (default: unlimited)
  -h, --help                  Show help
```

Exit codes:

- `0` — clean shutdown (SIGINT, duration reached)
- `1` — fatal error (permissions, invalid args)
- `2` — partial data written (error during sampling)

### Future (not in scope yet)

- **Graph/report generation** — generate HTML/PNG charts from collected CSV data
- **Summary statistics** — peak usage, average, time-above-threshold
- **Alert threshold** — notify when RAM usage exceeds N% for M consecutive samples
- **Multi-machine** — remote collection from other workstations

## Design constraints

- Must run on **Windows** (PowerShell 7, Python 3, or native binary)
- Must work while running alongside the monitored workload (low overhead)
- CSV must be trivially parseable by Python/pandas/LLM for downstream analysis
- No installation step required beyond placing the script/binary — no pip install,
  no package manager, no build step (single-file distribution)

## Decisions

- [x] **Language: F# (.NET 8+ NativeAOT)** — functional, concise, fits workspace conventions;
      NativeAOT produces self-contained native binary with minimal runtime footprint.
- [x] **Distribution: single native .exe** — `dotnet publish -c Release -r win-x64`,
      no .NET runtime required on target machine.
- [x] **NativeAOT compatibility verified** — `System.Diagnostics.PerformanceCounter`
      and `System.Diagnostics.Process` (replacing WMI) both work under NativeAOT trimming.
      Native binary: ~3.5 MB. PoC confirmed all memory counters, process enumeration,
      and CSV data flow work correctly.
- [x] **Process enumeration: System.Diagnostics.Process** — not WMI.
      `Process.GetProcesses()` provides `WorkingSet64` without additional NuGet packages.
      `System.Management` (WMI) had NativeAOT/.NET 10 compatibility issues and was unnecessary.
- [x] **Build environment**: .NET 10 SDK (`net10.0`), VS BuildTools 2022 with
      Desktop Development for C++ workload (required for NativeAOT linker).
      Project structure: single `MemLens.fsproj` under `src/MemLens/`.

## Build prerequisites

- [.NET 10 SDK](https://dotnet.microsoft.com/download)
- [Visual Studio BuildTools 2022](https://visualstudio.microsoft.com/downloads/#build-tools-for-visual-studio-2022)
  with **Desktop Development for C++** workload (`Microsoft.VisualStudio.Workload.VCTools`)

## Open decisions

- [ ] Whether to include a `report` subcommand for CSV → summary text
