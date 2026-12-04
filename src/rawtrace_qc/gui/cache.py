"""Cache extracted trace artifacts for the desktop workflow."""

from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass
from pathlib import Path

from rawtrace_qc import __version__
from rawtrace_qc.discovery import DiscoveryCandidate
from rawtrace_qc.errors import (
    ArtifactValidationError,
    ConfigurationError,
    NoScansError,
)
from rawtrace_qc.extractors.protocol import Extractor, PrecisionMode
from rawtrace_qc.models import ExtractionResult
from rawtrace_qc.traces import load_trace

_CACHE_OUTPUT_NAME = "trace"
# Layout 3 keys an entry without the selected MS levels, and an entry may hold
# only some levels. Changing this value leaves entries of other layouts unused.
_CACHE_LAYOUT = "3"


@dataclass(frozen=True, slots=True)
class CacheResult:
    """Store extraction paths and whether they were loaded from cache."""

    extraction: ExtractionResult
    cache_hit: bool


class TraceCache:
    """Store validated trace artifacts under content-metadata cache keys."""

    def __init__(self, directory: Path) -> None:
        """Create a cache in a `<major>.<minor>` subfolder of `directory`.

        Each `rawtrace-qc` major.minor version keeps its own entries, so traces
        from another such version are not reused. Patch releases share a folder.

        Args:
            directory: Root directory of the trace cache.
        """
        major_minor = ".".join(__version__.split(".")[:2])
        self.directory = Path(directory).expanduser().resolve() / major_minor

    def extract(
        self,
        candidate: DiscoveryCandidate,
        extractor: Extractor,
        *,
        precision_mode: PrecisionMode = "low",
        select_ms1: bool = True,
        select_msn: bool = True,
    ) -> CacheResult:
        """Load the requested artifacts of `candidate` or extract the missing ones.

        The cache key includes the resolved source path, source metadata,
        vendor, extractor class, and precision, but not the selected MS levels,
        so one entry holds the MS1 and MSn artifacts of an acquisition, as far
        as they were requested and exist. An entry is completed level by level:
        only a requested artifact that is absent or fails `load_trace()` is
        extracted, and it then replaces its file in the entry without touching
        the other artifact.

        A level that the acquisition does not have is not recorded, so it is
        extracted again on each request. If that extraction raises
        `NoScansError` while another requested artifact is in the entry, the
        present artifact is returned. Every other extraction error is raised,
        even if another requested artifact is in the entry.

        Args:
            candidate: Validated raw acquisition to extract.
            extractor: Vendor extractor used to create trace artifacts.
            precision_mode: Trace precision passed to the extractor.
            select_ms1: Whether the MS1 artifact is requested.
            select_msn: Whether the MSn artifact is requested.

        Returns:
            The requested artifacts that the entry holds, with a cache hit if
            no extraction ran.

        Raises:
            ConfigurationError: If the source signature cannot be read.
            NoScansError: If the acquisition has none of the requested levels.
        """
        source = candidate.path.expanduser().resolve()
        cache_directory = self.directory / _cache_key(
            source, candidate, extractor, precision_mode
        )
        requested = [
            level
            for level, selected in (("ms1", select_ms1), ("msn", select_msn))
            if selected
        ]
        present = _read_cached_artifacts(cache_directory, requested)
        missing = [level for level in requested if level not in present]
        if present and not missing:
            return CacheResult(_extraction_result(present), True)

        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix=".staging-", dir=self.directory
        ) as staging:
            try:
                result = extractor.extract(
                    source,
                    output_directory=Path(staging),
                    output_name=_CACHE_OUTPUT_NAME,
                    precision_mode=precision_mode,
                    select_ms1="ms1" in missing,
                    select_msn="msn" in missing,
                )
            except NoScansError:
                if not present:
                    raise
                result = ExtractionResult()
            extracted = {
                level: path
                for level, path in (("ms1", result.ms1_path), ("msn", result.msn_path))
                if path is not None
            }
            if extracted:
                cache_directory.mkdir(exist_ok=True)
            for level, path in extracted.items():
                present[level] = path.replace(cache_directory / path.name)
        return CacheResult(_extraction_result(present), False)


def _extraction_result(artifacts: dict[str, Path]) -> ExtractionResult:
    return ExtractionResult(
        ms1_path=artifacts.get("ms1"), msn_path=artifacts.get("msn")
    )


def _cache_key(
    source: Path,
    candidate: DiscoveryCandidate,
    extractor: Extractor,
    precision_mode: PrecisionMode,
) -> str:
    digest = hashlib.sha256()
    _update_digest(digest, _CACHE_LAYOUT)
    _update_digest(digest, str(source).casefold())
    _update_digest(digest, candidate.vendor)
    _update_digest(digest, candidate.format)
    extractor_type = type(extractor)
    _update_digest(
        digest,
        f"{extractor_type.__module__}.{extractor_type.__qualname__}",
    )
    _update_digest(digest, precision_mode)
    try:
        source_metadata = source.stat()
        _update_digest(digest, str(source_metadata.st_size))
        _update_digest(digest, str(source_metadata.st_mtime_ns))
        if source.is_dir():
            for member in sorted(
                source.iterdir(), key=lambda item: item.name.casefold()
            ):
                if not member.is_file():
                    continue
                metadata = member.stat()
                _update_digest(digest, member.name.casefold())
                _update_digest(digest, str(metadata.st_size))
                _update_digest(digest, str(metadata.st_mtime_ns))
    except OSError as error:
        raise ConfigurationError(
            f"Could not read source metadata for cache key {source}: {error}."
        ) from error
    return digest.hexdigest()[:16]


def _read_cached_artifacts(cache_directory: Path, levels: list[str]) -> dict[str, Path]:
    artifacts = {}
    for level in levels:
        path = cache_directory / f"{_CACHE_OUTPUT_NAME}.{level}-trace.parquet"
        if not path.is_file():
            continue
        try:
            load_trace(path)
        except ArtifactValidationError:
            continue
        artifacts[level] = path
    return artifacts


def _update_digest(digest: hashlib._Hash, value: str) -> None:
    digest.update(value.encode("utf-8"))
    digest.update(b"\0")
