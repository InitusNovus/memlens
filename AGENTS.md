# AGENTS.md — memlens

## Project Identity

This repository is a **Windows RAM usage monitor** that collects real-time memory data to build an evidence-based justification for a RAM upgrade request.

**Category**: PC Application (F# / .NET 8+ NativeAOT)

**Distribution**: Single self-contained `.exe` — `dotnet publish -c Release -r win-x64`, no .NET runtime required on the target machine.

**Target environment**: A single Windows + WSL2 developer workstation running OpenCode servers, Hermes agents, KiCad, Chrome (100–200+ tabs), and general development tools.

**Primary output**: CSV time-series file (one row per sample interval).

Full requirements: [SPEC.md](./SPEC.md).

---

## Operation Modes

State the current mode at session start. Modes for this repo:

- **Design** — refining SPEC.md, making architecture decisions, resolving open questions
- **Implementation** — writing F# source code, building, testing
- **Verification** — running the tool, validating CSV output, NativeAOT compatibility checks
- **Self-Governance** — updating this AGENTS.md, guidance/, project configuration

---

## Tech Stack

- .NET 10, F#
- NativeAOT (`-c Release -r win-x64 -p:PublishAot=true`)
- Fantomas formatter
- xUnit for testing
- `System.Diagnostics.PerformanceCounter` — RAM/Memory/Pagefile counters
- `System.Diagnostics.Process` — process enumeration (WorkingSet64)
- `GC.GetGCMemoryInfo()` — total physical RAM (PoC validated, may switch to P/Invoke `GlobalMemoryStatusEx`)

### Build Prerequisites

- .NET 10 SDK
- Visual Studio BuildTools 2022 with **Desktop Development for C++** workload
  (`Microsoft.VisualStudio.Workload.VCTools`) — required for NativeAOT linker

---

## Directory Structure (intended)

```
memlens/
├── AGENTS.md                    # This file
├── README.md                    # Quick start pointer
├── SPEC.md                      # Full requirements and design decisions
├── src/
│   └── MemLens/                 # Single F# project
│       ├── MemLens.fsproj
│       ├── Program.fs           # Entry point, CLI argument parsing
│       ├── Types.fs             # Domain types (Sample, Config, etc.)
│       ├── Collector.fs         # Performance counter / WMI data collection
│       ├── CsvWriter.fs         # CSV output formatting
│       └── SignalHandler.fs     # SIGINT/SIGTERM clean shutdown
├── tests/
│   └── MemLens.Tests/           # Unit tests
└── guidance/                    # Detailed procedures (when needed)
```

---

## Conventions

### FP-First Architecture

This is a **functional-first F# codebase** — write idiomatic FP, not C#/OOP-in-F#.

- **Pure functions as the default**. Side effects (I/O, WMI, perf counters, file writes)
  are pushed to the outer boundary of the program, never mixed into domain logic.
- **Modules + functions**, not classes + methods. A class is acceptable only when
  wrapping a native resource that needs `IDisposable` (e.g., `PerformanceCounter`).
- **No inheritance, no virtual dispatch**. Discriminated Unions + pattern matching
  replace class hierarchies.
- **Dependency injection via function arguments**, not constructor injection.
  Pass `Config` and resource handles explicitly as function parameters;
  do not build DI containers or service registrations.
- **No interfaces** unless the .NET BCL requires one (e.g., `IDisposable`).
- **No `null`**. Use `Option<'T>` for absence.
- **Immutability by default**. `let`, not `let mutable`. If mutation is unavoidable
  (perf-sensitive buffer), isolate it behind a pure interface and justify in a comment.

### F# Type Discipline

- **Discriminated Unions** for domain logic (exit codes, error variants, sample states)
- **Records** for structured data (`Sample`, `Config`, `ProcessInfo`)
- **Result<T, ErrorDU>** for error handling — not exceptions
- **Option<'T>** for presence/absence — not null
- Exceptions only at I/O boundaries (WMI calls, file I/O)

### Code Style

- Fantomas formatter — run before commit
- Compilation order matters in `.fsproj` — dependencies before dependents
- No `printfn` for production output — use structured logging or direct CSV writes
- No mutable state without explicit justification
- No global state — pass `Config` explicitly

### Error Handling

- CLI argument parsing errors → `exit 1`, message to stderr
- Sampling errors (single interval) → log to stderr, continue sampling, exit 2 at end
- SIGINT/SIGTERM → flush pending data, close CSV, exit 0

---

## Build, Test, Run

```powershell
# Build
dotnet build src/MemLens/

# Test
dotnet test tests/MemLens.Tests/

# Format
dotnet fantomas src/ tests/

# Publish (single-file native binary)
dotnet publish src/MemLens/ -c Release -r win-x64 -p:PublishAot=true

# Run
./src/MemLens/bin/Release/net8.0/win-x64/publish/MemLens.exe record -i 30 -o memlens.csv
```

---

## Execution Style

- **Evidence first**: verify claims against actual source files, not assumptions
- **SPEC is the contract**: all behavior must trace back to a SPEC.md requirement
- **NativeAOT constraints**: every dependency must be verified AOT-compatible;
  `System.Diagnostics.PerformanceCounter` and `System.Management` (WMI) must
  survive trimming — this is the #1 technical risk (see SPEC.md "Open decisions")
- **Keep it single-file**: no NuGet packages beyond what ships with .NET 8
- **Anti-loop discipline**: set explicit attempt limits; do not loop on WMI/perf counter
  failures — log and exit 2

---

## Reporting

- RUN_ID: `yyyymmdd-hhmm` (KST)
- Reports/ is append-only, immutable after session
- Mandatory for non-trivial sessions: Prompt_Record, Workspace_Snapshot, Final_Execution_Summary

---

## Versioning

Version is managed via `VERSION` file at the repo root. The build reads it and produces
a full SemVer string at build time.

### VERSION file format

```
version=0.1.0
status=prerelease
```

| Field | Purpose |
|-------|---------|
| `version` | SemVer base (`MAJOR.MINOR.PATCH`) — manually edited |
| `status` | `prerelease` \| `release` \| `postrelease` — manually edited |

### Version string produced

| status | Output (example) |
|--------|------------------|
| `prerelease` | `0.1.0-dev.master.260616.1317+8d2999d` |
| `release` | `0.1.0` |
| `postrelease` | `0.1.0+master.260616.1317+8d2999d` |

- Suffix: `{branch}.{yyMMdd}.{HHmm}` auto-generated at build time
- Git commit hash appended by .NET SDK automatically
- `-` separator = pre-release (not yet 0.1.0)
- `+` separator = build metadata (post-release, next version undecided)

### Version bump workflow

1. Edit `VERSION`: change `version=` for SemVer bump, `status=` for phase change
2. Commit: the version change is part of the repo history
3. Build produces the new version string automatically
4. Use `memlens --version` to verify

---

## Open Decisions

Tracked in [SPEC.md](./SPEC.md) "Open decisions":

1. `report` subcommand — CSV → summary text (out of scope for now)
