# rawtrace-qc developer documentation

This document is for developers and AI agents who change rawtrace-qc. It describes the design, the conventions, and the behavior that a change must keep. End-user instructions belong in `README.md`.

## Rules for every change

Follow these rules first, because the rest of the design depends on them:

- **Put behavior in the library.** The GUI and the CLI present results to the user. Filesystem traversal, vendor rules, validation, and error classification belong in the library, so that all clients behave in the same way.
- **Never accept the Thermo license for the user.** Only an explicit user action accepts it: `accept_thermo_license()`, `rawtrace-qc thermo accept-license`, or the **Accept license** button. Extraction and installation never accept it. Tests accept it with the real helper, but only in temporary folders (see [Testing](#testing)).
- **Validate every trace artifact.** Producers and consumers use the contract in `rawtrace_qc.traces`, so an invalid artifact fails with `ArtifactValidationError`.
- **Keep optional dependencies optional.** The core package must import without Cyclopts and without PySide6.
- **Do not guess scientific meaning.** For example, a Bruker MSn row is a frame aggregate and not one precursor spectrum.
- **Run everything through `uv`.** Do not add a dependency without the agreement of the maintainer.
- **Run the checks and add tests.** See [Checks](#checks) and [Testing](#testing).

## Terms

Use these terms consistently in code and in documentation:

| Term | Meaning |
|---|---|
| Acquisition | One Thermo `.raw` file or one Bruker `.d` folder. User-facing text calls it a raw file. |
| Candidate | An acquisition that discovery accepted. |
| Trace artifact | A schema-v1 Snappy Parquet file with one row for each scan or frame. |
| Processed table | A report-ready Arrow table for one acquisition, one MS level, and one FAIMS CV. |
| Channel | A plotted value, such as `total_ion_current`. The report labels it TIC or BPC. |
| Helper | The external `ThermoScanHeaderExtractor` program. User-facing text calls it the Thermo tool. |
| Managed helper | The helper in the application data folder, which rawtrace-qc installs itself. |

## Architecture

Data moves through five stages, and each stage only uses the output of the previous stage:

1. `discovery` turns input paths into candidates.
2. `extractors` turn a candidate into trace artifacts.
3. `traces` loads a trace artifact into a validated `TraceArtifact`.
4. `processing` turns a `TraceArtifact` into processed tables.
5. `report` turns processed tables into one HTML file.

The packages in `src/rawtrace_qc` have these responsibilities:

| Package | Responsibility | Internal imports |
|---|---|---|
| `errors`, `models`, `environment` | Shared exceptions, `ExtractionResult`, and application data paths. | None |
| `discovery` | Finds and validates acquisitions. Knows nothing about extraction. | `errors` |
| `traces` | Defines, reads, writes, and validates the schema-v1 contract. | `errors` |
| `thermo` | Pins, installs, locates, checks, and runs the helper. | `environment`, `errors` |
| `extractors` | Vendor extractors that write trace artifacts. | `errors`, `models`, `thermo`, `traces` |
| `workflows` | Batch extraction and `create_extractor()`. | `discovery`, `errors`, `extractors`, `models`, `thermo` |
| `processing` | Splits artifacts into processed tables. Knows nothing about plots. | `errors`, `traces` |
| `report` | Builds a renderer-neutral document and renders the HTML. Reads no files. | `errors`, `processing` |
| `cli` | Cyclopts commands. Clients only. | `discovery`, `errors`, `thermo`, `workflows` |
| `gui` | PySide6 application and its services. Clients only. | All of the above except `cli` |

Do not add an import that goes against this table. `thermo.runner` imports a type from `extractors` only under `TYPE_CHECKING`, so there is no import cycle at runtime.

The GUI package currently contains services without any Qt dependency: `cache.py`, `reporting.py`, `workflow.py`, `patterns.py`, and `config.py`. Because `TraceCache` and `generate_report()` live there, other clients cannot use them without importing from `gui`. See [Add reports to the CLI](#add-reports-to-the-cli).

## Checks

Install all dependencies, including both extras:

```bash
uv sync --all-extras
```

After a code change, apply the formatter and the linter, and then run the type checker and the tests:

```bash
uv run ruff format
uv run ruff check --fix
uv run pyrefly check
uv run pytest
```

CI in `.github/workflows/ci.yml` runs the following checks with the locked dependencies, so a change must pass all of them:

- `ruff check .` and `ruff format --check .`.
- `pyrefly check`, which covers only `src`.
- `pytest -m "not network" --cov` on Ubuntu and Windows with Python 3.13 and 3.14.
- The full test suite, including the `network` tests and the tests with the real Thermo helper, in a separate `test-full` job on Windows and Ubuntu with Python 3.12 and on macOS (arm64) with Python 3.14. Only this job downloads the Thermo helper. Its test step sets `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR` to a folder in the runner's temporary directory, and the job does not accept the license itself; the tests accept it in their own temporary folders.

Ruff settings differ between source and tests. Source files use 88 characters and the rules `E`, `F`, `I`, `UP`, and `B`. Because `tests/ruff.toml` replaces this configuration, tests use 120 characters and the default Ruff rules.

## Testing

Tests are in `tests/unit` and `tests/integration`. A collection hook adds the `unit` or `integration` marker from the folder, while tests that need the network carry an explicit `network` marker.

```bash
uv run pytest -m unit
uv run pytest -m integration
uv run pytest -m "not network"
```

The `network` marker also appears on tests in `tests/unit`, so only `-m "not network"` excludes all network access.

Write tests in this way:

- Group test methods in a class named after the tested function or class, such as `class TestDiscover:`.
- Use a descriptive method name, and do not add docstrings or comments to test methods.
- Put helpers and fixtures before the tests, which is the opposite of the module order in source files.
- Put shared helpers in `tests/support`.

Some test fixtures have special rules:

- **Bruker:** The `bruker_fixture` in `tests/conftest.py` builds a small SQLite `analysis.tdf`, so these tests need no external files.
- **Thermo:** `tests/data/thermo/exploris480_ms1_dia_3cycles.raw` is a real acquisition. Its `README.md` lists the expected output.
- **License folder:** An autouse session fixture in `tests/conftest.py` sets `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR` to a temporary folder before any test runs, so no test reads or changes the license acceptance of the developer or of the CI runner. A test that needs its own license state requests `isolated_thermo_config`, which builds on `isolated_data_directory` and sets the variable to a folder in the test's `tmp_path`.
- **Mock helper:** Unit tests use `MockThermoHelper`, which keeps the license state in memory and writes nothing to disk. Use it where the real helper cannot be used, for example in unit tests or for failures it cannot produce on demand.
- **Data folder:** `tests/unit/conftest.py` gives every unit test the `isolated_data_directory` fixture from `tests/conftest.py`. It points the application data folder at a temporary folder and removes `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR`, so the license folder of a unit test is `thermo_config_directory()` in that temporary folder. Tests with the real helper therefore belong in `tests/integration`.
- **Real helper:** Integration tests use the session fixture `thermo_helper_executable`. It extracts the downloaded archive into `tests/.cache`, accepts the license in the session's temporary license folder, and returns that helper, which tests pass as an explicit path. It never uses the managed helper of the user. It skips the test on an unsupported system or when the archive cannot be downloaded. A separate session fixture purges `tests/.cache` after 24 hours.
- **Network:** Use `urlopen_or_skip()` from `tests/support/network.py`. It skips on network and proxy failures, but it fails on a missing asset.
- **Qt:** GUI tests use `pytest.importorskip` and the `offscreen` Qt platform, so they run without a display. An autouse fixture in `tests/unit/conftest.py` deletes the top-level widgets that a test leaves behind, because closing a window only hides it and leftover widgets make every later GUI test slower. It uses PySide6 only when a test has already imported it.

`tests/integration/test_thermo_helper_integration.py` tests the license flow with the real helper.

## Code conventions

- Put `from __future__ import annotations` as the first import in every module.
- Order a module from high to low abstraction: public API first, private helpers last.
- Do not add a trailing comma only to force a multiline layout. Let `ruff format` decide.
- Use frozen dataclasses with slots for models, and validate options in `__post_init__`.
- Use `StrEnum` for fixed sets of values.
- Export the public API from the `__init__.py` of each package.
- Write Google-style docstrings in American English with ASCII characters. They must work with `mkdocstrings`.
- Describe defaults in docstrings in a fixed form, such as `If True (default), ...` or `Defaults to 3.`.

Error messages must help a user who is not a developer. Say what went wrong, name the invalid value with `!r`, and say how to fix it:

```python
raise ConfigurationError(f"Invalid mode {mode!r}. Must be one of 'read' or 'write'.")
```

Expected failures derive from `RawtraceError` in `errors.py`. Clients catch this base class and show its message. The main subclasses are these:

- `ConfigurationError` for invalid options.
- `DiscoveryError` for a source that discovery cannot traverse.
- `ExtractionError` for a problem with one acquisition. Its `path` attribute names that acquisition. Both extractors raise its subclasses where they fit: `AcquisitionAccessError` (the acquisition cannot be opened, for example because it is locked), `AcquisitionReadError` (not readable in its vendor format), `NoScansError` (none of the requested MS levels has scans), and `TraceWriteError` (the trace files cannot be written).
- `ArtifactValidationError` for a contract violation.
- `ProcessingError` and `ReportError` for invalid input to those stages.
- `ThermoHelperError` and its subclasses for a problem with the helper rather than the file. `is_thermo_setup_error()` tells setup problems, which setting up the helper fixes, from per-file failures such as a `ThermoHelperCommandError`. The CLI and the GUI use it to report a Thermo file as "helper not ready" or as failed.
- `OperationCancelledError` for a cancellation by the caller.

Git commits use the Conventional Commits format with a scope where it helps, such as `fix(gui): ...` or `feat(thermo): ...`. Write the summary as an imperative sentence.

## Discovery

`discovery` provides these entry points:

- `discover(source, options)` scans one directory.
- `discover_inputs(inputs, options)` accepts files, directories, and glob patterns. Patterns support `*`, `?`, `[ab]`, and a recursive `**`.
- `inspect_path(path, options)` checks one path and also returns the reason for a skip.
- `validate_path(path, options)` checks one path and returns only the candidate or `None`.

Results keep three outcomes apart, so that clients can explain each of them:

- `candidates` are complete acquisitions.
- `skipped` are recognized acquisitions that were not accepted. The reason is `too_recent`, `too_small`, `incomplete`, or `inaccessible`.
- `issues` are problems with an input or with traversal. An input without candidates gets the code `no_ready_candidates` if it contains skipped acquisitions, and `no_candidates` otherwise.

An invalid or symlinked source raises `DiscoveryError`. Other file types are not acquisitions, so discovery does not report them.

Discovery applies these rules:

- Suffixes match in upper and lower case.
- A Thermo candidate is a regular file with a `.raw` suffix.
- A Bruker candidate is a `.d` directory with a non-empty `.tdf` file and a `.tdf_bin` file. The size and age checks apply to the `.tdf_bin` file.
- Recursive traversal does not follow symlinks. It also does not enter a `.d` directory that contains a `.tdf` or `.tdf_bin` file, even if discovery does not accept that directory.
- `**` is always recursive. `DiscoveryScope` only controls the traversal of concrete directories.
- `DiscoveryOptions` defaults to no size check and no age check. A check with the value `0` is off. The GUI uses 1 MB and 2 minutes by default.

## Extraction

Both extractors implement the `Extractor` protocol, and `create_extractor()` selects one by vendor. `extract_batch()` adds discovery and checks the helper state once for a batch. If the helper is not ready, it skips Thermo candidates and still processes Bruker candidates.

All extractors share this behavior:

- The output names are `<name>.ms1-trace.parquet` and `<name>.msn-trace.parquet`, where `<name>` keeps the `.raw` or `.d` suffix by default.
- Both levels are selected by default, and an unavailable level is then left out.
- If you select one level and the acquisition does not have it, or the acquisition has no scans at all, the extractor raises `NoScansError`.
- If you select no level, the extractor checks the input and writes nothing.
- Precision `low` writes float32 trace values, and `high` writes float64.
- An existing output with the same name is overwritten.

`tests/unit/test_extractor_contract.py` runs for every extractor, but it only covers a selection without levels and invalid options. Each extractor has its own tests for the other shared behavior.

`BrukerExtractor` reads SQLite tables directly, with these rules:

- It requires a file named `analysis.tdf`, although discovery accepts any `.tdf` name.
- `Frames` must contain `Id`, `Time`, and `MsMsType`. `SummedIntensities` becomes the TIC, and `MaxIntensity` becomes the base peak intensity if they exist.
- `GlobalMetadata.AcquisitionDateTime` is required and must contain a timezone. `AnalysisId` becomes `source_id` if it exists.
- `MsMsType` 0 is MS1, and all other values are MS2. Frames in `DiaFrameMsMsInfo` are also MS2.
- MSn rows have the granularity `frame-aggregate`, because one frame can contain several precursor isolation events.
- We use the native `MaxIntensity` and not the interpolated BPC trace. The BPC trace follows only MS1 frames, so it differs strongly from `MaxIntensity` for MSn frames.
- It does not write the `faims_cv` or `injection_time_ms` columns, and it does not read the `.tdf_bin` file.

`ThermoExtractor` runs the helper in a temporary folder in the destination, validates the result, and only then moves the files to their final names. A failure therefore leaves no partial output. The default timeout is 600 seconds, and the `cancel` event stops a running helper immediately.

## Trace artifacts

The specification in `docs/scan-trace-spec.md` is the source of truth for the schema-v1 contract. `traces/schema.py` with `validate_trace()` is its reference implementation, and `load_trace()` and `write_trace()` call `validate_trace()`.

`traces/schema.py` describes the contract as data. `TRACE_COLUMNS` has a `ColumnDefinition` for each column: logical type, required or optional, implemented or reserved, unit, the files that may contain it, and the bit width that the spec fixes. `TRACE_METADATA` has a `MetadataDefinition` for each metadata field: required or recommended, and the allowed values. `validate_trace()` reads its checks from this model; it does not check the `files` of a column. `tests/unit/test_scan_trace_spec.py` parses the tables in the spec and fails when they and `schema.py` disagree.

| Column | Status |
|---|---|
| `scan_id`, `retention_time_sec`, `ms_level` | Required, no nulls |
| `total_ion_current`, `base_peak_intensity`, `injection_time_ms` | Optional, a null means a failed row |
| `faims_cv` | Optional, a null means a failed row, other values must be finite |
| `base_peak_mz`, `polarity`, `precursor_mz`, `isolation_window_lower_mz`, `isolation_window_upper_mz` | Reserved, not implemented |

Parquet metadata has required and optional fields:

- **Required:** `schema_version`, `vendor`, `source_filename`, `ms_level_file`, `precision_mode`, and `row_granularity`.
- **Optional:** `generator`, `extracted_at`, `acquisition_start_time`, `source_id`, and `acquisition_path`. `load_trace()` returns `None` for a missing field.

Other rules apply as well:

- Files must use Snappy compression.
- Float columns have the bit width that the spec fixes: `retention_time_sec`, `total_ion_current`, and `base_peak_intensity` are 32-bit in precision mode `low` and 64-bit in `high`, `faims_cv` and `injection_time_ms` are always 32-bit, and the reserved m/z columns are always 64-bit. Both strict modes check this.
- A trace has at least one row, `scan_id` is unique, and rows are sorted by `retention_time_sec`, then by `scan_id`. Both strict modes check this.
- An `ms1` file contains only level 1, and an `msn` file contains only levels 2 and higher.
- `strict=True` rejects reserved and unknown columns. `strict=False` checks the type of known columns and ignores unknown columns.
- `source_filename` is the original raw-file name and does not depend on the output name.

## Processing

`process_traces()` turns artifacts into one `ProcessedTable` for each MS level and FAIMS CV. It sorts rows by retention time, converts the time to minutes, and moves the MS level, the CV, and the provenance into `ProcessedTableMetadata`. It reads only the channels in `_REPORT_CHANNELS` in `process.py`.

The default options select MS levels 1 and 2, so MS3 rows and higher do not reach the report. `FaimsProcessingMode.SPLIT` is the only implemented mode, and `COMBINED` raises `NotImplementedError` for tables with FAIMS values. `minimum_faims_percentage` removes CVs with too few rows. A selected MS level with FAIMS CVs missing for some scans raises `ProcessingError`, because those scans cannot be assigned to a CV.

## Reports

`build_report()` creates a renderer-neutral `ReportDocument`, so that another renderer can reuse it. `render_html()` and `write_html()` take processed tables, call `build_report()`, and then return or write the HTML.

`report/html.py` contains the page template and its JavaScript, and the plots are built in the browser. Python uses Plotly only to embed `plotly.js`. Reports embed it by default, so they work offline, whereas `asset_mode="cdn"` loads it from the Plotly CDN.

Keep this behavior when you change the report:

- **Input:** The report accepts only `ProcessedTable` instances. A non-finite value raises `ReportError`, while a null value stays a gap in the trace.
- **Channels:** All available channels are selected by default. A requested channel that is not available raises `ConfigurationError`.
- **Order:** The default order is `acquisition_start_time`, then `rawfile_name`. Sorting in the **Metadata** tab also controls the order of the plots and the selectors.
- **Colors:** A trace color stays the same for a source, which is identified by `source_id` or else by the raw-file name. Facility red is reserved for the reference trace.
- **Reference:** The reference overrides the color of its trace. Overlay draws it last, so it appears on top, while Pairwise draws it first, so it stays behind the comparison trace. Stacked keeps the sort order.
- **Pairwise:** This view requires a reference and plots it with one comparison trace. The arrow keys move through the traces unless another form field has the keyboard input.
- **Metadata:** `ReportOptions(metadata_fields=...)` selects the fields. `acquisition_path` is available but not shown by default.
- **Payload:** The HTML embeds its data as JSON in `<script type="application/json">` blocks: one `rawtrace-report-data` block for everything except the traces, and one `rawtrace-trace-data` block per trace, in report order, before the main script. Every block is escaped so that `<`, `>` and `&` cannot appear in it. The split is needed because browsers limit one string or text node to about 2^29 characters, and V8 (Chrome, Edge) has the lowest limit at 2^29 − 24. A trace block longer than 90% of that limit raises `ReportError` that names the trace, before any file or folder is written.

## Thermo helper

The helper is a separate program with its own Thermo license, so we do not bundle it. `thermo/specification.py` pins its version and the SHA-256 digest of each archive. rawtrace-qc pins all six upstream runtimes: `win-x64` and `win-arm64` as ZIP archives, and `linux-x64`, `linux-arm64`, `osx-x64`, and `osx-arm64` as `.tar.gz` archives. On Linux, the helper needs glibc, so it does not run on Alpine Linux or other musl-based systems. On macOS, it needs macOS 14 or later. `thermo.runner.describe_helper_start_failure()` explains why the helper cannot be started (a missing execute bit on POSIX, or missing glibc on Linux).

Rawtrace-qc finds the helper in one of two ways:

- A caller can give an explicit path to the executable or to its folder. If this path does not lead to the executable, rawtrace-qc raises `ThermoHelperNotFoundError` and does not use the managed helper instead.
- Without an explicit path, rawtrace-qc uses the managed helper in `<user_data_dir>/tools/thermoscanheaderextractor/<version>/<runtime>/`.

`<user_data_dir>` is the application data folder of the user account, which `default_data_directory()` returns. It cannot be changed, so the library, the CLI and the desktop application always find the same managed helper and, unless `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR` is set, the same license folder. `thermo/paths.py` builds all folders of the helper below it: `managed_thermo_helper_directory()` returns the install folder of a runtime, and `thermo_config_directory()` the license folder of a version. Both share the version folder `tools/thermoscanheaderextractor/<version>/`, and both paths are absolute.

`get_thermo_helper_status()` has no side effects and returns one of these states: `READY`, `NOT_INSTALLED`, `UNLICENSED`, `INVALID_VERSION`, or `UNSUPPORTED_PLATFORM`. It reports an unusable explicit path as `NOT_INSTALLED`. In contrast, `locate_thermo_helper()` returns the executable or raises a specific `ThermoHelperError`.

`install_thermo_helper()` verifies the digest before it extracts the archive, and it installs through a temporary staging folder. The pinned asset sets the archive format, ZIP or `.tar.gz`. Extraction accepts only regular files and directories with safe relative paths, and it sets the execute bit of the executable, because copying the members drops their file modes. It never runs the helper and never accepts the license. It raises an error on a conflicting installation unless the caller passes `overwrite=True`.

The helper is the only authority on the license state:

- `--license-status` changes nothing. It exits with code 0 if the terms are accepted and with code 4 if not, and in both cases prints one line with the path of the acceptance marker file. It exits with code 5 and prints nothing if it cannot determine that path, for example because `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR` is relative. `query_license_status()` runs it and returns a `ThermoLicenseStatus` with `accepted` and `marker_path`. Exit code 5 raises `ThermoHelperConfigError`, another code raises `ThermoHelperCommandError`, and unreadable output raises `ThermoHelperOutputError`.
- `get_thermo_helper_status()` reports the marker path as `license_marker_path`. On exit code 5, the state is `UNLICENSED` with `license_marker_path` None, which `ThermoHelperStatus.license_folder_unusable` reports, and `locate_thermo_helper()` raises, `extract_batch()` reports, and `rawtrace-qc thermo status` explains a `ThermoHelperConfigError` instead of `ThermoHelperLicenseError`. Any other failure of `--license-status` gives the state `INVALID_VERSION`, because the helper itself does not work.
- `--thermo-license` prints the terms without accepting them.
- `--agree-to-terms` records acceptance in the folder that `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR` names. `accept_thermo_license()` returns early if `--license-status` already reports acceptance. Otherwise, it runs this command and confirms the state with `--license-status`.

rawtrace-qc keeps the acceptance in its own data folder, in `<user_data_dir>/tools/thermoscanheaderextractor/<version>/config/`, which `thermo_config_directory()` returns:

- The library starts every helper process with `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR` set to this folder, as `thermo_helper_environment()` builds it. If the variable is already set and not empty, the library passes its value on unchanged, so a user can choose another folder. It never changes `os.environ`. The helper creates the folder when it records the acceptance.
- The folder belongs to the helper version and not to a runtime folder, so `install --overwrite` keeps the acceptance. A helper given by an explicit path uses the folder of the pinned version.
- The helper itself only checks that a marker file exists, not which license version was accepted. A folder per helper version therefore makes users accept the terms of each new helper version once.
- A helper that you run by hand uses its own per-user location, so it reports the license as not accepted unless you set the variable to this folder.

Branch only on exit codes, never on the helper's stderr. The helper uses these exit codes, and `ThermoExtractor` raises these errors for them:

| Code | Meaning | `ThermoExtractor` raises |
|---|---|---|
| 0 | Success. At least one non-empty trace file was written. | Nothing |
| 1 | Invalid usage. A call without arguments also exits with 1. | `ThermoHelperCommandError` (a bug in rawtrace-qc) |
| 2 | The input file is missing or not accessible. | `AcquisitionAccessError` |
| 3 | The input is not a readable `.raw` file. | `AcquisitionReadError` |
| 4 | The license is not accepted. | `ThermoHelperLicenseError` |
| 5 | The license or config folder cannot be used. | `ThermoHelperConfigError` |
| 6 | The output files could not be written. | `TraceWriteError` |
| 7 | Internal error of the helper. | `ThermoHelperCommandError` |
| 8 | None of the requested MS levels has scans, so nothing was written. | `NoScansError` |

Before it starts the helper, `ThermoExtractor` opens the raw file once and raises `AcquisitionAccessError` if that fails, because on Linux and macOS the helper reports a file without read permission with exit code 3, as if it were corrupt. Any other code means a crash or a newer helper, and `ThermoExtractor` raises `ThermoHelperCommandError`. On POSIX, a negative code is a signal. Exit code 0 without any requested trace file raises `ThermoHelperExecutionError`, because it is a helper bug. A timeout raises `ExtractionError`, and an `OSError` while rawtrace-qc creates or fills the output folder raises `TraceWriteError`.

## CLI

`rawtrace-qc` has the commands `extract` and `thermo` (`status`, `install`, `show-license`, and `accept-license`). Run them with `--help` to see the options. All commands find the Thermo tool and its license acceptance in the application data folder of the user account, as the desktop application does. `thermo install` installs the managed helper there. `thermo status`, `thermo show-license`, and `thermo accept-license` can use another helper with `--helper-path`, but `extract` always uses the managed helper. The license acceptance is recorded in the data folder also for a helper given with `--helper-path`, unless `THERMO_SCAN_HEADER_EXTRACTOR_CONFIG_DIR` is set. `thermo show-license` only prints the terms and never accepts them. `thermo status` prints the path of the acceptance marker file when the helper reports it. `thermo install --from-archive` installs from a local `.zip` or `.tar.gz` archive. The optional dependency is imported inside `main()`, so a missing Cyclopts gives a clear message with exit code 2.

`extract` prints one entry for each acquisition, then any Thermo setup problems and discovery issues, and finally a summary. Its exit code is 1 if any acquisition did not succeed or if discovery reported any issue. The first case includes Thermo acquisitions that were skipped because the helper was not ready. Acquisitions that discovery skipped do not change the exit code unless they leave an input without candidates.

## GUI

Most Qt code is in `app.py`, `thermo_tool.py`, and `theme.py`. These modules load PySide6 with `import_module` and pass the Qt modules as arguments, so that importing them does not require PySide6. Long tasks run as `QRunnable` workers in the global thread pool.

The other modules hold logic that you can test without Qt:

- `workflow.py` holds the selection state and the reasons for excluding a file.
- `patterns.py` filters candidates by name. Include patterns are combined with OR, and any matching exclude pattern wins.
- `config.py` stores settings in `<user_data_dir>/config.json`.
- `reporting.py` coordinates cached extraction, processing, and report writing.
- `cache.py` stores trace artifacts.

`generate_report()` leaves out a file that fails and continues with the others. It raises `ConfigurationError` only if no file remains. Cancelling keeps finished extractions in the cache and does not exclude the current file.

The **Report** card in Settings selects the MS levels of a report: MS1 traces, MS2 traces, or both, with MS1 only as the default. `GuiSettings` stores them as `report_ms1` and `report_ms2` (in `config.json` as `"report": {"ms1": ..., "ms2": ...}`, where a missing key gives the defaults), and at least one must be selected. "MS2" maps to the msn artifact, and processing keeps only MS level 2 of it. The GUI passes the selection to `ReportGenerationOptions(select_ms1=..., select_msn=...)` when a report starts, and `generate_report()` passes it to `TraceCache.extract()`, so a level that is not selected is neither extracted nor cached. The Settings button is disabled from the start of **Generate report**, including the Thermo tool check, until the run ends, so the selection cannot change during a run.

A `NoScansError` from extraction excludes the file with `ExclusionReason.MS_LEVEL_MISSING` and a detail in GUI terms, such as "The file contains no MS2 scans.", when one level is selected. With both levels selected, `NoScansError` means that the file has no scans at all, which a level change cannot fix, so the file is excluded with `EXTRACTION_FAILED`. With one level selected, a file without any scans also raises `NoScansError` and gets `MS_LEVEL_MISSING`, because the error does not tell the two cases apart. When Apply or Save changes the MS level selection, `RawFileSelection.restore_ms_level_exclusions()` restores the `MS_LEVEL_MISSING` files with their previous checkbox state; a Thermo file gets the Thermo exclusion instead while the helper is not ready. Other settings changes do not restore these files.

The GUI always uses the managed helper. Its Thermo Tool window shows the path of the acceptance marker file, and if the helper cannot use its license folder (exit code 5), it shows the message of the status and does not offer **Accept license**. While the helper is not ready, all Thermo files are excluded, even if their traces are cached, and they return automatically when the helper becomes ready.

`TraceCache` keeps entries in `<cache_directory>/<major>.<minor>/<key>/`, so that patch releases share entries while other versions extract again. The cache does not delete old folders. The key is the first 16 hexadecimal characters of a SHA-256 digest over these values:

- The cache layout, the resolved source path, the vendor, and the format.
- The extractor class and the precision.
- The size and modification time of the source and, for a folder, of its direct member files.

One entry holds the MS1 and the MSn artifact of an acquisition and is completed level by level. `TraceCache.extract()` extracts only the requested artifacts that are absent or invalid, into a staging folder, and then moves each new file into the entry, where it replaces an invalid file and leaves the other artifact alone. A failed extraction therefore changes nothing in the entry, and an interruption between two moves leaves one valid artifact, whose missing partner is extracted on the next request. A request counts as a cache hit only if no extraction ran. If the acquisition lacks a requested level (`NoScansError`) and another requested artifact is in the entry, the present artifact is returned; every other error is raised, even if another level is cached. Change `_CACHE_LAYOUT` if existing entries must not be used again.

## Common changes

### Add a vendor

1. Add the values to `Vendor` and `FileFormat`, and add a validator to `discovery/policies.py`.
2. Add the validator to the default registration in `discovery/discover.py`.
3. Write an extractor that implements `Extractor` and writes through `write_trace()`.
4. Add it to `create_extractor()`.
5. Add it to the parameters of `tests/unit/test_extractor_contract.py`.
6. Add tests for the other shared behavior in [Extraction](#extraction), because the contract tests do not cover it.

### Add a channel

1. Add the column as implemented in `traces/schema.py` and in the spec, and let the extractors write it.
2. Add it to `_REPORT_CHANNELS` in `processing/process.py`.
3. Add a display definition to `CHANNEL_SPECS` in `report/channels.py`.

### Change the helper version

1. Update the version, the asset names, and the digests of all runtimes in `thermo/specification.py`.
2. Update the unit tests that contain the old version, which you can find with a search in `tests/unit`.
3. Run the tests with the `network` marker, which compare the pinned digests with the GitHub release.
4. Check the helper's changelog for changes to `--license-status`, the exit codes, and the output files, and update [Thermo helper](#thermo-helper).

### Add reports to the CLI

Move `TraceCache` and `generate_report()` from `gui` into `workflows`, because they do not need Qt. `ExclusionReason` and `FileExclusion` must move too, since `reporting.py` uses them. Then call the workflow from a new command in `cli`.

### Release a version

1. Set the version in `pyproject.toml`, and run `uv lock`.
2. Rename `[Unreleased]` in `CHANGELOG.md` to `[X.Y.Z] - YYYY-MM-DD`.
3. Check that CI passes on `main`, then push the tag `vX.Y.Z`.

The tag starts `.github/workflows/release.yml`. It checks that the tag matches the version in `pyproject.toml` and that the newest changelog entry is `## [X.Y.Z] - YYYY-MM-DD`, runs `ci.yml`, builds the package, and checks that the wheel's `rawtrace-qc --version` prints the version. It then publishes to PyPI with trusted publishing from the GitHub environment `pypi`, and creates a GitHub release with the newest changelog entry and the built files. PyPI comes before the GitHub release, because a version can never be uploaded to PyPI again, while a GitHub release can be redone.

If a job fails before the PyPI upload, nothing has been published: re-run the failed jobs for a flaky failure, or fix the problem, delete the tag, and tag the fixed commit. If only the GitHub release fails, re-run that job.

### Add media to the documentation

Media files are on the separate `media` branch in `docs/screenshots/`, so that they do not increase the size of `main`. Name a file `<subject>-v<N>.<ext>`, and never change a published file. Link to it with a full `raw.githubusercontent.com` URL, because PyPI cannot display relative links.

## Known gaps

- FAIMS runs are split by CV, and the combined mode is not implemented.
- MS2 traces are of limited use, and a better presentation is planned. The GUI therefore reports only MS1 traces by default.
- `ProcessingOptions` has no channel filter. The report selects the channels.
- Precision is not reduced for compact HTML output.
- The report shows `acquisition_start_time` as written. Thermo times are the local clock time of the acquisition computer without a time zone, and Bruker times are UTC, so the order of mixed-vendor reports is approximate.
- The cache key does not contain the helper version, so a helper change within one `major.minor` version reuses existing entries.
- The cache does not record that an acquisition lacks an MS level, so a requested level that the acquisition does not have is extracted again on each request. For Thermo, each attempt starts the helper, which reads the scan headers before it fails. A file that has only some of the requested levels is therefore never a cache hit. A rewrite of the cache is planned.

## Maintain this document

Update this document in the same change when a public API, a contract, a convention, or a known gap changes. Describe the current behavior only, and put plans in [Known gaps](#known-gaps). Do not insert hard line breaks in Markdown paragraphs.
