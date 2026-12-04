"""Unit tests for GUI extraction, cache, helper, and report services."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from rawtrace_qc.discovery import DiscoveryCandidate, FileFormat, Vendor
from rawtrace_qc.errors import (
    ConfigurationError,
    ExtractionError,
    NoScansError,
    OperationCancelledError,
    ProcessingError,
    ThermoHelperCommandError,
    ThermoHelperConfigError,
    ThermoHelperExecutableNotFoundError,
    ThermoHelperExecutionError,
    ThermoHelperLicenseError,
    ThermoHelperOutputError,
)
from rawtrace_qc.extractors import BrukerExtractor, ThermoExtractor
from rawtrace_qc.gui.cache import CacheResult, TraceCache
from rawtrace_qc.gui.config import GuiSettings, load_settings, save_settings
from rawtrace_qc.gui.reporting import (
    ExcludedFile,
    ReportGenerationOptions,
    ReportProgress,
    ReportStage,
    ReportStorageMode,
    generate_report,
)
from rawtrace_qc.gui.workflow import ExclusionReason, FileExclusion
from rawtrace_qc.models import ExtractionResult
from rawtrace_qc.report import ReportAssetMode, ReportOptions
from rawtrace_qc.traces import load_trace


def _bruker_candidate(path: Path) -> DiscoveryCandidate:
    return DiscoveryCandidate(path, Vendor.BRUKER, FileFormat.D)


def _remove_msn_frames(acquisition: Path) -> None:
    with closing(sqlite3.connect(acquisition / "analysis.tdf")) as connection, connection:
        connection.execute("DELETE FROM Frames WHERE Id > 1")
        connection.execute("DELETE FROM DiaFrameMsMsInfo")
        connection.commit()


class _RecordingExtractor(BrukerExtractor):
    def __init__(self, msn_error: Exception | None = None) -> None:
        self.selections: list[tuple[bool, bool]] = []
        self.msn_error = msn_error

    def extract(self, input_path: Path, output_directory: Path | None = None, **kwargs: Any) -> ExtractionResult:
        self.selections.append((kwargs["select_ms1"], kwargs["select_msn"]))
        if self.msn_error is not None and kwargs["select_msn"]:
            raise self.msn_error
        return super().extract(input_path, output_directory, **kwargs)


class TestGuiSettings:
    def test_theme_mode_defaults_to_system(self) -> None:
        assert GuiSettings().theme_mode == "system"

    @pytest.mark.parametrize("theme_mode", ("system", "light", "dark"))
    def test_accepts_supported_theme_modes(self, theme_mode: str) -> None:
        assert GuiSettings(theme_mode=theme_mode).theme_mode == theme_mode

    def test_rejects_unsupported_theme_mode(self) -> None:
        with pytest.raises(ConfigurationError, match="GUI theme mode"):
            GuiSettings(theme_mode="sepia")

    def test_persists_and_loads_theme_mode(self, tmp_path: Path) -> None:
        config_path = tmp_path / "settings.json"

        save_settings(GuiSettings(theme_mode="dark"), config_path)

        assert load_settings(config_path).theme_mode == "dark"

    def test_uses_system_theme_mode_for_legacy_settings(self, tmp_path: Path) -> None:
        config_path = tmp_path / "settings.json"
        config_path.write_text("{}", encoding="utf-8")

        loaded = load_settings(config_path)

        assert loaded.theme_mode == "system"
        assert (loaded.report_ms1, loaded.report_ms2) == (True, False)


class TestTraceCache:
    def test_extracts_once_and_loads_valid_artifacts_on_second_call(self, bruker_fixture: Path, tmp_path: Path) -> None:
        cache = TraceCache(tmp_path / "cache")
        candidate = _bruker_candidate(bruker_fixture)

        first = cache.extract(candidate, BrukerExtractor(), select_msn=False)
        second = cache.extract(candidate, BrukerExtractor(), select_msn=False)

        assert first.cache_hit is False
        assert second.cache_hit is True
        assert second.extraction == first.extraction
        assert second.extraction.ms1_path is not None
        assert second.extraction.ms1_path.is_file()
        assert len(second.extraction.ms1_path.parent.name) == 16
        assert second.extraction.ms1_path.name == "trace.ms1-trace.parquet"
        assert load_trace(second.extraction.ms1_path).metadata["source_filename"] == bruker_fixture.name

    def test_entry_is_completed_with_only_the_missing_level(self, bruker_fixture: Path, tmp_path: Path) -> None:
        cache = TraceCache(tmp_path / "cache")
        candidate = _bruker_candidate(bruker_fixture)
        extractor = _RecordingExtractor()

        first = cache.extract(candidate, extractor, select_msn=False)
        second = cache.extract(candidate, extractor)

        assert extractor.selections == [(True, False), (False, True)]
        assert second.cache_hit is False
        assert second.extraction.ms1_path == first.extraction.ms1_path
        assert second.extraction.msn_path.parent == first.extraction.ms1_path.parent

    def test_entry_with_both_levels_serves_an_ms1_request_as_a_cache_hit(
        self, bruker_fixture: Path, tmp_path: Path
    ) -> None:
        cache = TraceCache(tmp_path / "cache")
        candidate = _bruker_candidate(bruker_fixture)
        first = cache.extract(candidate, BrukerExtractor())

        second = cache.extract(candidate, BrukerExtractor(), select_msn=False)

        assert second.cache_hit is True
        assert second.extraction == ExtractionResult(ms1_path=first.extraction.ms1_path)

    def test_file_with_one_ms_level_extracts_the_missing_level_again_on_each_request(
        self, bruker_fixture: Path, tmp_path: Path
    ) -> None:
        _remove_msn_frames(bruker_fixture)
        cache = TraceCache(tmp_path / "cache")
        candidate = _bruker_candidate(bruker_fixture)

        first = cache.extract(candidate, BrukerExtractor())
        second = cache.extract(candidate, BrukerExtractor())

        assert first.cache_hit is False
        assert second.cache_hit is False
        assert second.extraction == first.extraction
        assert second.extraction.msn_path is None
        with pytest.raises(NoScansError):
            cache.extract(candidate, BrukerExtractor(), select_ms1=False)

    def test_error_while_extracting_the_missing_level_propagates_and_keeps_the_entry(
        self, bruker_fixture: Path, tmp_path: Path
    ) -> None:
        cache = TraceCache(tmp_path / "cache")
        candidate = _bruker_candidate(bruker_fixture)
        extractor = _RecordingExtractor(msn_error=OperationCancelledError("stopped"))
        first = cache.extract(candidate, extractor, select_msn=False)
        content = first.extraction.ms1_path.read_bytes()

        with pytest.raises(OperationCancelledError):
            cache.extract(candidate, extractor)

        assert list(first.extraction.ms1_path.parent.iterdir()) == [first.extraction.ms1_path]
        assert first.extraction.ms1_path.read_bytes() == content

    def test_interrupted_extraction_leaves_no_entry_and_the_next_run_extracts_all_levels(
        self, bruker_fixture: Path, tmp_path: Path
    ) -> None:
        class InterruptedExtractor(BrukerExtractor):
            def extract(
                self, input_path: Path, output_directory: Path | None = None, **kwargs: Any
            ) -> ExtractionResult:
                BrukerExtractor().extract(input_path, output_directory, **{**kwargs, "select_msn": False})
                raise OperationCancelledError("stopped")

        cache = TraceCache(tmp_path / "cache")
        candidate = _bruker_candidate(bruker_fixture)

        with pytest.raises(OperationCancelledError):
            cache.extract(candidate, InterruptedExtractor())
        complete = cache.extract(candidate, BrukerExtractor())

        assert list(cache.directory.iterdir()) == [complete.extraction.ms1_path.parent]
        assert complete.cache_hit is False
        assert complete.extraction.msn_path.is_file()

    def test_unreadable_artifact_is_replaced_and_the_other_artifact_is_kept(
        self, bruker_fixture: Path, tmp_path: Path
    ) -> None:
        cache = TraceCache(tmp_path / "cache")
        candidate = _bruker_candidate(bruker_fixture)
        extractor = _RecordingExtractor()
        first = cache.extract(candidate, extractor)
        first.extraction.ms1_path.write_bytes(b"not parquet")
        msn_content = first.extraction.msn_path.read_bytes()

        second = cache.extract(candidate, extractor)
        third = cache.extract(candidate, extractor)

        assert extractor.selections == [(True, True), (True, False)]
        assert second.cache_hit is False
        assert third.cache_hit is True
        assert load_trace(third.extraction.ms1_path).table.num_rows > 0
        assert third.extraction.msn_path.read_bytes() == msn_content

    def test_failed_extraction_leaves_no_staging_directory(self, tmp_path: Path) -> None:
        cache = TraceCache(tmp_path / "cache")
        source = tmp_path / "broken.d"
        source.mkdir()

        with pytest.raises(ExtractionError):
            cache.extract(_bruker_candidate(source), BrukerExtractor())

        assert list(cache.directory.iterdir()) == []

    @pytest.mark.parametrize(
        ("version", "folder"),
        [("1.2.3", "1.2"), ("0.10.0", "0.10"), ("1.2.0rc1", "1.2"), ("1.2", "1.2")],
    )
    def test_entries_are_stored_in_a_folder_named_after_the_major_and_minor_version(
        self, bruker_fixture: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str, folder: str
    ) -> None:
        monkeypatch.setattr("rawtrace_qc.gui.cache.__version__", version)

        result = TraceCache(tmp_path / "cache").extract(_bruker_candidate(bruker_fixture), BrukerExtractor())

        assert result.extraction.ms1_path.parent.parent == (tmp_path / "cache" / folder).resolve()

    def test_patch_version_bump_reuses_cached_traces(
        self, bruker_fixture: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        candidate = _bruker_candidate(bruker_fixture)
        monkeypatch.setattr("rawtrace_qc.gui.cache.__version__", "1.2.3")
        first = TraceCache(tmp_path / "cache").extract(candidate, BrukerExtractor())

        monkeypatch.setattr("rawtrace_qc.gui.cache.__version__", "1.2.4")
        second = TraceCache(tmp_path / "cache").extract(candidate, BrukerExtractor())

        assert second.cache_hit is True
        assert second.extraction == first.extraction

    @pytest.mark.parametrize("new_version", ("1.3.0", "2.0.0"))
    def test_minor_or_major_version_bump_extracts_again_and_keeps_the_old_folder(
        self, bruker_fixture: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new_version: str
    ) -> None:
        candidate = _bruker_candidate(bruker_fixture)
        monkeypatch.setattr("rawtrace_qc.gui.cache.__version__", "1.2.3")
        first = TraceCache(tmp_path / "cache").extract(candidate, BrukerExtractor())

        monkeypatch.setattr("rawtrace_qc.gui.cache.__version__", new_version)
        second = TraceCache(tmp_path / "cache").extract(candidate, BrukerExtractor())

        assert second.cache_hit is False
        assert second.extraction.ms1_path != first.extraction.ms1_path
        assert first.extraction.ms1_path.is_file()


class TestReportGeneration:
    def test_generates_a_permanent_report_and_reuses_the_cache(self, bruker_fixture: Path, tmp_path: Path) -> None:
        candidate = _bruker_candidate(bruker_fixture)
        options = ReportGenerationOptions(
            storage_mode=ReportStorageMode.PERMANENT,
            output_directory=tmp_path / "reports",
            output_name="qc.html",
            report_options=ReportOptions(asset_mode=ReportAssetMode.CDN),
            select_msn=True,
        )
        cache = TraceCache(tmp_path / "cache")

        first = generate_report((candidate,), cache, options=options)
        second = generate_report((candidate,), cache, options=options)

        assert first.output_path == (tmp_path / "reports" / "qc.html").resolve()
        assert first.output_path.is_file()
        assert first.processed_table_count == 2
        assert first.cache_hits == 0
        assert second.cache_hits == 1

    def test_file_with_only_ms1_is_included_when_both_levels_are_selected(
        self, bruker_fixture: Path, tmp_path: Path
    ) -> None:
        _remove_msn_frames(bruker_fixture)
        candidate = _bruker_candidate(bruker_fixture)
        options = ReportGenerationOptions(
            storage_mode=ReportStorageMode.PERMANENT,
            output_directory=tmp_path / "reports",
            output_name="qc.html",
            report_options=ReportOptions(asset_mode=ReportAssetMode.CDN),
            select_msn=True,
        )

        result = generate_report((candidate,), TraceCache(tmp_path / "cache"), options=options)

        assert result.included == (candidate,)
        assert result.excluded == ()
        assert result.processed_table_count == 1

    def test_options_reject_a_selection_without_ms_levels(self) -> None:
        with pytest.raises(ConfigurationError, match="at least one MS level"):
            ReportGenerationOptions(select_ms1=False)

    def test_thermo_generation_uses_extractor_with_managed_helper(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source_path = tmp_path / "sample.raw"
        source_path.touch()
        candidate = DiscoveryCandidate(source_path, Vendor.THERMO, FileFormat.RAW)
        trace_path = tmp_path / "cache" / "sample.raw.ms1-trace.parquet"
        options = ReportGenerationOptions(
            storage_mode=ReportStorageMode.PERMANENT,
            output_directory=tmp_path / "reports",
            output_name="thermo.html",
        )
        cache = TraceCache(tmp_path / "cache")
        helper_paths: list[Path | None] = []

        def fake_cache_extract(
            cached_candidate: DiscoveryCandidate,
            extractor: ThermoExtractor,
            **_kwargs: object,
        ) -> CacheResult:
            assert cached_candidate == candidate
            assert isinstance(extractor, ThermoExtractor)
            helper_paths.append(extractor._helper_path)
            return CacheResult(ExtractionResult(ms1_path=trace_path), False)

        monkeypatch.setattr(cache, "extract", fake_cache_extract)
        monkeypatch.setattr("rawtrace_qc.gui.reporting.load_trace", lambda _path: object())
        monkeypatch.setattr("rawtrace_qc.gui.reporting.process_traces", lambda artifacts: tuple(artifacts))
        monkeypatch.setattr(
            "rawtrace_qc.gui.reporting.write_html",
            lambda _tables, path, *, options: path,
        )

        result = generate_report((candidate,), cache, options=options)

        assert helper_paths == [None]
        assert result.output_path == tmp_path / "reports" / "thermo.html"
        assert result.processed_table_count == 1


class TestReportGenerationWithBadFiles:
    def _candidates(self, tmp_path: Path, *names: str) -> tuple[DiscoveryCandidate, ...]:
        return tuple(DiscoveryCandidate(tmp_path / name, Vendor.THERMO, FileFormat.RAW) for name in names)

    def _options(self, tmp_path: Path) -> ReportGenerationOptions:
        return ReportGenerationOptions(
            storage_mode=ReportStorageMode.PERMANENT,
            output_directory=tmp_path / "reports",
            output_name="qc.html",
        )

    def _cache(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        bad_extract: Iterable[str] = (),
        no_scans: Iterable[str] = (),
        unready_helper: Iterable[str] = (),
        no_artifacts: Iterable[str] = (),
        bad_load: Iterable[str] = (),
        bad_process: Iterable[str] = (),
        no_rows: Iterable[str] = (),
    ) -> TraceCache:
        cache = TraceCache(tmp_path / "cache")
        bad_extract, no_artifacts = set(bad_extract), set(no_artifacts)
        bad_load, bad_process, no_rows = set(bad_load), set(bad_process), set(no_rows)

        self.extract_kwargs: list[dict[str, object]] = []

        def fake_extract(candidate: DiscoveryCandidate, _extractor: object, **kwargs: object) -> CacheResult:
            self.extract_kwargs.append(kwargs)
            name = candidate.path.name
            if name in bad_extract:
                raise OSError(f"cannot read {name}")
            if name in set(no_scans):
                raise NoScansError(f"Acquisition {name!r} contains no MSn data.", path=candidate.path)
            if name in set(unready_helper):
                raise ThermoHelperLicenseError(f"license not accepted for {name}")
            if name in no_artifacts:
                return CacheResult(ExtractionResult(), False)
            return CacheResult(ExtractionResult(ms1_path=candidate.path), name.startswith("cached"))

        def fake_load(path: Path) -> str:
            if path.name in bad_load:
                raise ValueError(f"cannot load {path.name}")
            return path.name

        def fake_process(artifacts: list[str]) -> tuple[str, ...]:
            if bad_process.intersection(artifacts):
                raise ProcessingError(f"cannot process {artifacts[0]}")
            return () if no_rows.intersection(artifacts) else tuple(artifacts)

        written: list[object] = []

        def fake_write(tables: list[str], path: Path, *, options: object) -> Path:
            written.extend(tables)
            return path

        monkeypatch.setattr(cache, "extract", fake_extract)
        monkeypatch.setattr("rawtrace_qc.gui.reporting.load_trace", fake_load)
        monkeypatch.setattr("rawtrace_qc.gui.reporting.process_traces", fake_process)
        monkeypatch.setattr("rawtrace_qc.gui.reporting.write_html", fake_write)
        self.written = written
        return cache

    @pytest.mark.parametrize(
        ("failure", "reason", "detail"),
        [
            ("bad_extract", ExclusionReason.EXTRACTION_FAILED, "cannot read bad.raw"),
            ("unready_helper", ExclusionReason.THERMO_NOT_READY, "license not accepted for bad.raw"),
            ("no_artifacts", ExclusionReason.PROCESSING_FAILED, "no MS1 or MS2 scans"),
            ("bad_load", ExclusionReason.PROCESSING_FAILED, "cannot load bad.raw"),
            ("bad_process", ExclusionReason.PROCESSING_FAILED, "cannot process bad.raw"),
            ("no_rows", ExclusionReason.PROCESSING_FAILED, "no MS1 or MS2 scans"),
        ],
    )
    def test_bad_file_is_excluded_and_the_report_contains_the_other_files_in_order(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str, reason: ExclusionReason, detail: str
    ) -> None:
        candidates = self._candidates(tmp_path, "first.raw", "bad.raw", "last.raw")
        cache = self._cache(tmp_path, monkeypatch, **{failure: ("bad.raw",)})
        notified: list[ExcludedFile] = []

        result = generate_report(candidates, cache, options=self._options(tmp_path), on_excluded=notified.append)

        assert result.included == (candidates[0], candidates[2])
        assert self.written == ["first.raw", "last.raw"]
        assert result.processed_table_count == 2
        assert result.excluded == tuple(notified)
        assert notified[0].candidate == candidates[1]
        assert notified[0].exclusion.reason is reason
        assert detail in notified[0].exclusion.detail

    @pytest.mark.parametrize(
        ("select_ms1", "select_msn", "reason", "detail"),
        [
            (True, False, ExclusionReason.MS_LEVEL_MISSING, "The file contains no MS1 scans."),
            (False, True, ExclusionReason.MS_LEVEL_MISSING, "The file contains no MS2 scans."),
            (True, True, ExclusionReason.EXTRACTION_FAILED, "The file contains no MS1 or MS2 scans."),
        ],
    )
    def test_file_without_the_selected_ms_levels_is_excluded_with_a_gui_worded_detail(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        select_ms1: bool,
        select_msn: bool,
        reason: ExclusionReason,
        detail: str,
    ) -> None:
        candidates = self._candidates(tmp_path, "good.raw", "bad.raw")
        cache = self._cache(tmp_path, monkeypatch, no_scans=("bad.raw",))
        options = replace(self._options(tmp_path), select_ms1=select_ms1, select_msn=select_msn)

        result = generate_report(candidates, cache, options=options)

        assert [(kwargs["select_ms1"], kwargs["select_msn"]) for kwargs in self.extract_kwargs] == [
            (select_ms1, select_msn)
        ] * 2
        assert result.included == (candidates[0],)
        assert result.excluded[0].exclusion == FileExclusion(reason, detail)

    @pytest.mark.parametrize(
        ("failure", "expected"),
        [
            ("bad_extract", "OSError: cannot read bad.raw"),
            ("bad_load", "ValueError: cannot load bad.raw"),
            ("bad_process", "cannot process bad.raw"),
        ],
    )
    def test_detail_names_the_type_of_unexpected_errors_but_not_of_library_errors(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str, expected: str
    ) -> None:
        candidates = self._candidates(tmp_path, "good.raw", "bad.raw")
        cache = self._cache(tmp_path, monkeypatch, **{failure: ("bad.raw",)})

        result = generate_report(candidates, cache, options=self._options(tmp_path))

        assert result.excluded[0].exclusion.detail == expected

    @pytest.mark.parametrize(
        ("error", "reason"),
        [
            (ThermoHelperLicenseError("no license"), ExclusionReason.THERMO_NOT_READY),
            (ThermoHelperConfigError("folder"), ExclusionReason.THERMO_NOT_READY),
            (
                ThermoHelperCommandError("crashed", returncode=7, stdout="", stderr=""),
                ExclusionReason.EXTRACTION_FAILED,
            ),
            (ThermoHelperExecutableNotFoundError("gone", stdout="", stderr=""), ExclusionReason.THERMO_NOT_READY),
            (ThermoHelperExecutionError("access denied", stdout="", stderr=""), ExclusionReason.EXTRACTION_FAILED),
            (ThermoHelperOutputError("not UTF-8", stdout="", stderr=""), ExclusionReason.EXTRACTION_FAILED),
        ],
    )
    def test_helper_errors_count_as_not_ready_only_if_setting_up_the_helper_can_solve_them(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, reason: ExclusionReason
    ) -> None:
        candidates = self._candidates(tmp_path, "good.raw", "bad.raw")
        cache = self._cache(tmp_path, monkeypatch)
        working_extract = cache.extract

        def fake_extract(candidate: DiscoveryCandidate, extractor: object, **kwargs: object) -> CacheResult:
            if candidate.path.name == "bad.raw":
                raise error
            return working_extract(candidate, extractor, **kwargs)

        monkeypatch.setattr(cache, "extract", fake_extract)

        result = generate_report(candidates, cache, options=self._options(tmp_path))

        assert result.excluded[0].exclusion.reason is reason
        assert result.excluded[0].exclusion.detail == str(error)

    def test_raises_when_every_file_is_excluded_and_writes_no_report(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        candidates = self._candidates(tmp_path, "a.raw", "b.raw")
        cache = self._cache(tmp_path, monkeypatch, bad_extract=("a.raw",), bad_load=("b.raw",))
        notified: list[ExcludedFile] = []

        with pytest.raises(ConfigurationError, match="None of the 2 selected file"):
            generate_report(candidates, cache, options=self._options(tmp_path), on_excluded=notified.append)

        assert len(notified) == 2
        assert self.written == []

    def test_progress_counts_every_file_including_bad_ones_through_all_stages(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        candidates = self._candidates(tmp_path, "cached.raw", "bad.raw", "last.raw")
        cache = self._cache(tmp_path, monkeypatch, bad_extract=("bad.raw",))
        progress: list[ReportProgress] = []

        generate_report(candidates, cache, options=self._options(tmp_path), on_progress=progress.append)

        assert [(item.stage, item.current, item.total) for item in progress] == [
            (ReportStage.EXTRACTING, 1, 3),
            (ReportStage.EXTRACTING, 2, 3),
            (ReportStage.EXTRACTING, 3, 3),
            (ReportStage.PROCESSING, 1, 2),
            (ReportStage.PROCESSING, 2, 2),
            (ReportStage.WRITING, 0, 0),
        ]
        assert progress[2].cache_hits == 1

    def test_setting_cancel_stops_before_the_next_file_without_excluding_or_writing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        candidates = self._candidates(tmp_path, "a.raw", "b.raw")
        cache = self._cache(tmp_path, monkeypatch)
        cancel = threading.Event()
        progress: list[ReportProgress] = []
        notified: list[ExcludedFile] = []

        def cancel_after_first(item: ReportProgress) -> None:
            progress.append(item)
            cancel.set()

        with pytest.raises(OperationCancelledError):
            generate_report(
                candidates,
                cache,
                options=self._options(tmp_path),
                on_progress=cancel_after_first,
                on_excluded=notified.append,
                cancel=cancel,
            )

        assert len(progress) == 1
        assert notified == []
        assert self.written == []

    def test_cancelled_extraction_is_not_treated_as_a_bad_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        candidates = self._candidates(tmp_path, "a.raw")
        cache = self._cache(tmp_path, monkeypatch)
        notified: list[ExcludedFile] = []

        def cancelled_extract(*_args: object, **_kwargs: object) -> CacheResult:
            raise OperationCancelledError("stopped")

        monkeypatch.setattr(cache, "extract", cancelled_extract)

        with pytest.raises(OperationCancelledError):
            generate_report(candidates, cache, options=self._options(tmp_path), on_excluded=notified.append)

        assert notified == []

    def test_thermo_extractor_receives_the_cancel_event(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        candidates = self._candidates(tmp_path, "a.raw")
        cache = self._cache(tmp_path, monkeypatch)
        cancel = threading.Event()
        received: list[object] = []

        def recording_extract(
            candidate: DiscoveryCandidate, extractor: ThermoExtractor, **_kwargs: object
        ) -> CacheResult:
            received.append(extractor._cancel)
            return CacheResult(ExtractionResult(ms1_path=candidate.path), False)

        monkeypatch.setattr(cache, "extract", recording_extract)

        generate_report(candidates, cache, options=self._options(tmp_path), cancel=cancel)

        assert received == [cancel]


class TestReportProgressMessage:
    @pytest.mark.parametrize(
        ("progress", "expected"),
        [
            (ReportProgress(ReportStage.EXTRACTING, 3, 12, "s.raw"), "Extracting 3 of 12: s.raw"),
            (ReportProgress(ReportStage.EXTRACTING, 3, 12, "s.raw", 2), "Extracting 3 of 12 (2 cached): s.raw"),
            (ReportProgress(ReportStage.PROCESSING, 2, 2, "s.raw"), "Processing traces 2 of 2"),
            (ReportProgress(ReportStage.WRITING), "Writing report..."),
        ],
    )
    def test_describes_each_stage(self, progress: ReportProgress, expected: str) -> None:
        assert progress.message == expected
