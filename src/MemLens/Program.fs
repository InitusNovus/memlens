module MemLens.Program

open System
open System.Reflection
open System.Threading
open MemLens.Types
open MemLens.Collector
open MemLens.CsvWriter

// ── Version ──

let showVersion () =
    let infoVersion =
        Assembly.GetExecutingAssembly()
            .GetCustomAttribute<AssemblyInformationalVersionAttribute>()
        |> Option.ofObj
        |> Option.map (fun attr -> attr.InformationalVersion)
        |> Option.defaultValue "0.1.0"
    printfn $"memlens {infoVersion}"

// ── Argument parsing ──

let showHelp () =
    printfn "memlens record [options]"
    printfn ""
    printfn "Options:"
    printfn "  -i, --interval <seconds>    Sample interval (default: 30)"
    printfn "  -o, --output <path>         CSV output path (default: ./memlens-<date>.csv)"
    printfn "  -n, --top <count>           Number of top processes per sample (default: 15)"
    printfn "  -d, --duration <seconds>    Stop after N seconds (default: unlimited)"
    printfn "  -h, --help                  Show help"
    printfn "  -V, --version               Show version"

let parseArgs (argv: string[]) : Result<Config, MemLensError> =
    if argv.Length > 0 && argv[0] <> "record" then
        Error (InvalidArgs $"Unknown subcommand: {argv[0]}. Use 'record'.")
    elif argv.Length = 0 || (argv.Length = 1 && argv[0] = "record") then
        Ok Config.defaultConfig
    else
        let args =
            // Skip "record" if present
            if argv[0] = "record" then argv[1..] else argv
            |> Array.toList

        let rec loop acc = function
            | "-h" :: _ | "--help" :: _ ->
                showHelp()
                // Return default config but caller should handle help display
                Ok Config.defaultConfig

            | ("-i" | "--interval") :: v :: rest ->
                match Int32.TryParse(v) with
                | true, n when n > 0 ->
                    loop { acc with IntervalSec = n } rest
                | _ ->
                    Error (InvalidArgs $"Invalid interval: {v}")

            | ("-o" | "--output") :: v :: rest ->
                loop { acc with OutputPath = v } rest

            | ("-n" | "--top") :: v :: rest ->
                match Int32.TryParse(v) with
                | true, n when n > 0 ->
                    loop { acc with TopCount = n } rest
                | _ ->
                    Error (InvalidArgs $"Invalid top count: {v}")

            | ("-d" | "--duration") :: v :: rest ->
                match Int32.TryParse(v) with
                | true, n when n > 0 ->
                    loop { acc with DurationSec = Some n } rest
                | _ ->
                    Error (InvalidArgs $"Invalid duration: {v}")

            | unknown :: _ ->
                Error (InvalidArgs $"Unknown option: {unknown}")

            | [] -> Ok acc

        loop Config.defaultConfig args

// ── Sampling loop ──

let private runLoop (config: Config) : ExitCode =
    // Open CSV file first
    match openFile config.OutputPath with
    | Error e ->
        eprintfn $"Fatal: {e.Message}"
        ExitCode.FatalError
    | Ok writer ->
        use _writer = writer
        use counters = new MemoryCounters()

        // Warm-up: discard first sample to let rate counters settle
        collectSample counters config.TopCount |> ignore

        let mutable shutdownRequested = false
        let mutable hadErrors = false
        let startTime = DateTime.Now
        let durationSuffix =
            match config.DurationSec with Some d -> $", duration: {d}s" | None -> ""

        // SIGINT/SIGTERM handler
        Console.CancelKeyPress.AddHandler(fun _ args ->
            args.Cancel <- true
            shutdownRequested <- true
            eprintfn "\nShutting down...")

        eprintfn $"Recording to {config.OutputPath} (interval: {config.IntervalSec}s, top: {config.TopCount}){durationSuffix}"

        let mutable sampleCount = 0

        // Summary tracking
        let mutable peakUsedPct = 0.0
        let mutable peakUsedTs = ""
        let mutable peakCommitPct = 0.0
        let mutable peakCommitTs = ""
        let mutable sumCommitPct = 0.0
        let mutable maxHardFaults = 0.0
        let mutable sumHardFaults = 0.0
        let mutable hardFaultsCount = 0

        while not shutdownRequested do
            match config.DurationSec with
            | Some d when (DateTime.Now - startTime).TotalSeconds >= float d ->
                eprintfn "Duration reached."
                shutdownRequested <- true
            | _ ->
                match collectSample counters config.TopCount with
                | Ok sample ->
                    match writeSample writer sample with
                    | Ok () ->
                        sampleCount <- sampleCount + 1
                        let ts = sample.Timestamp.ToString("HH:mm:ss")
                        eprintfn $"  [{sampleCount}] {ts}  used: {sample.UsedPct:F1}%%  commit: {sample.CommitPct:F1}%%  avail: {sample.AvailableGB:F2} GB"

                        // Update summary stats
                        if sample.UsedPct > peakUsedPct then
                            peakUsedPct <- sample.UsedPct
                            peakUsedTs <- ts
                        if sample.CommitPct > peakCommitPct then
                            peakCommitPct <- sample.CommitPct
                            peakCommitTs <- ts
                        sumCommitPct <- sumCommitPct + sample.CommitPct
                        if sample.HardFaultsPerSec > maxHardFaults then
                            maxHardFaults <- sample.HardFaultsPerSec
                        sumHardFaults <- sumHardFaults + sample.HardFaultsPerSec
                        hardFaultsCount <- hardFaultsCount + 1
                    | Error e ->
                        eprintfn $"Warning: {e.Message}"
                        hadErrors <- true
                | Error e ->
                    eprintfn $"Warning: {e.Message}"
                    hadErrors <- true

                if not shutdownRequested then
                    Thread.Sleep(config.IntervalSec * 1000)

        // Clean shutdown
        closeFile writer

        // Print summary
        if sampleCount > 0 then
            let avgCommit = sumCommitPct / float sampleCount
            let meanHf = if hardFaultsCount > 0 then sumHardFaults / float hardFaultsCount else 0.0
            let duration = DateTime.Now - startTime
            eprintfn ""
            eprintfn "--- memlens summary ---"
            eprintfn $"  Samples:          {sampleCount}"
            eprintfn $"  Duration:          {duration.Hours}h{duration.Minutes:D2}m{duration.Seconds:D2}s"
            eprintfn $"  Peak used:        {peakUsedPct:F1}%% ({peakUsedTs})"
            eprintfn $"  Avg commit:       {avgCommit:F1}%%"
            eprintfn $"  Peak commit:      {peakCommitPct:F1}%% ({peakCommitTs})"
            eprintfn $"  Max hard faults/s: {maxHardFaults:F1}"
            eprintfn $"  Mean hard faults/s: {meanHf:F1}"
            eprintfn ""

        eprintfn $"Done. {sampleCount} samples written to {config.OutputPath}."

        if hadErrors then ExitCode.PartialData else ExitCode.CleanShutdown

// ── Entry point ──

[<EntryPoint>]
let main argv =
    // Check for help flag early (before "record" check)
    if argv |> Array.exists (fun a -> a = "-v" || a = "-V" || a = "--version") then
        showVersion()
        0
    elif argv |> Array.exists (fun a -> a = "-h" || a = "--help") then
        showHelp()
        0
    else
        match parseArgs argv with
        | Error e ->
            eprintfn $"Error: {e.Message}"
            eprintfn "Run 'memlens -h' for usage."
            int ExitCode.FatalError

        | Ok config ->
            int (runLoop config)
