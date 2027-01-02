"""Manifest storage, traversal and checksum operations."""
from __future__ import annotations

import calendar
import csv
import fnmatch
import hashlib
import io
import ntpath
import os
import re
import stat
import tempfile
import zlib
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

MANIFEST = "checksum_tree.csv"
GPG4WIN_MANIFEST = "sha256sum.txt"
IGNORE = "checksum_tree_ignore.txt"
OUTPUT = "checksum_tree_output.txt"
OUTPUT_PATTERN = re.compile(r"checksum_tree_output_\d{8}_\d{6}_\d{6}Z(?:_\d+)?\.txt")
TEMP_MANIFEST_PATTERN = re.compile(r"\.checksum_tree_[a-z0-9_]+\.tmp")
ALGORITHM = "sha256"
ALGORITHMS = {
    "crc32": 8,
    "md5": 32,
    "sha256": 64,
    "blake2b": 128,
    "sha512": 128,
    "sha3_512": 128,
}
CSV_FIELDS = ("filename", "checksum", "algorithm", "last_calculated_at",
              "last_verification_attempt_at", "last_successful_verification_at", "last_verification_status")
VERIFICATION_STATUSES = ("-", "ok", "mismatch", "missing_file", "error")
RESERVED = (MANIFEST, GPG4WIN_MANIFEST, IGNORE, OUTPUT)
UTC = timezone.utc


def is_reserved(name: str) -> bool:
    return (name in RESERVED or OUTPUT_PATTERN.fullmatch(name) is not None
            or TEMP_MANIFEST_PATTERN.fullmatch(name) is not None)


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_date(value: str) -> datetime:
    if len(value) == 10:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return date.astimezone(UTC)


def months_ago(months: int, now: datetime | None = None) -> datetime:
    if months < 1:
        raise ValueError("Months must be positive")
    now = now or datetime.now(UTC)
    index = now.year * 12 + now.month - 1 - months
    year, month = divmod(index, 12)
    month += 1
    if year < 1:
        raise ValueError("Date outside supported range")
    return now.replace(year=year, month=month,
                       day=min(now.day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class Record:
    digest: str
    algorithm: str
    last_calculated_at: str
    last_verification_attempt_at: str = "-"
    last_successful_verification_at: str = "-"
    last_verification_status: str = "-"


def with_verification(record: Record, status: str) -> Record:
    if status not in VERIFICATION_STATUSES or status == "-":
        raise ValueError(f"Invalid verification status: {status}")
    now = timestamp()
    return replace(record, last_verification_attempt_at=now, last_verification_status=status,
                   last_successful_verification_at=now if status == "ok" else record.last_successful_verification_at)


def validate_entry(name: str, digest: str, algorithm: str = ALGORITHM) -> None:
    if (not name or name in (".", "..") or is_reserved(name)
            or any(c in name for c in "/\\\r\n")):
        raise ValueError("Invalid filename")
    if algorithm not in ALGORITHMS:
        raise ValueError(f"Unsupported algorithm: {algorithm}")
    if len(digest) != ALGORITHMS[algorithm] or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError(f"Invalid {algorithm} checksum")


def parse_gpg4win(path: Path, content: str) -> dict[str, Record]:
    records = {}
    for number, line in enumerate(io.StringIO(content, newline=""), 1):
        line = line.removesuffix("\n").removesuffix("\r")
        try:
            if line[64:66] != "  ":
                raise ValueError("Expected SHA-256 checksum, two spaces, and filename")
            digest, name = line[:64].lower(), ntpath.basename(line[66:])
            validate_entry(name, digest)
            if name in records:
                raise ValueError("Duplicate filename")
            records[name] = Record(digest, ALGORITHM, "-")
        except ValueError as exc:
            raise ValueError(f"{path}:{number}: {exc}") from exc
    return records


def read_manifest(directory: Path) -> dict[str, Record]:
    path = directory / MANIFEST
    if path.is_symlink():
        raise ValueError(f"Refusing symlink manifest: {path}")
    if not path.exists():
        source = directory / GPG4WIN_MANIFEST
        if source.is_symlink():
            raise ValueError(f"Refusing symlink manifest: {source}")
        if not source.exists():
            return {}
        original = source.read_bytes()
        records = parse_gpg4win(source, original.decode("utf-8-sig"))
        write_manifest(directory, records)
        if source.is_symlink() or source.read_bytes() != original:
            raise OSError(f"Source changed during migration; leaving it in place: {source}")
        source.unlink()
        return records
    with path.open(encoding="utf-8-sig", newline="") as handle:
        content = handle.read()
    if not content:
        return {}
    records = {}
    header = next(csv.reader(io.StringIO(content, newline="")), [])
    if tuple(header) == CSV_FIELDS:
        try:
            reader = csv.reader(io.StringIO(content, newline=""), strict=True)
            next(reader)
            for row in reader:
                name, digest, algorithm, calculated, attempted, successful, status = row
                validate_entry(name, digest, algorithm)
                if name in records:
                    raise ValueError("Duplicate filename")
                for date in (calculated, attempted, successful):
                    if date != "-":
                        parse_date(date)
                if status not in VERIFICATION_STATUSES:
                    raise ValueError(f"Invalid verification status: {status}")
                records[name] = Record(digest, algorithm, calculated, attempted, successful, status)
        except (ValueError, csv.Error) as exc:
            raise ValueError(f"{path}: Invalid CSV: {exc}") from exc
    else:
        raise ValueError(f"{path}: Unsupported CSV header")
    return records


def write_manifest(directory: Path, records: dict[str, Record]) -> None:
    path = directory / MANIFEST
    if path.is_symlink():
        raise ValueError(f"Refusing symlink: {path}")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow(CSV_FIELDS)
    for name, record in sorted(records.items()):
        validate_entry(name, record.digest, record.algorithm)
        writer.writerow((name, record.digest, record.algorithm, record.last_calculated_at,
                         record.last_verification_attempt_at, record.last_successful_verification_at,
                         record.last_verification_status))
    atomic_write(path, buffer.getvalue())


def atomic_write(path: Path, content: str) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                         prefix=".checksum_tree_", suffix=".tmp",
                                         dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def is_hidden(path: Path, metadata: os.stat_result | None = None) -> bool:
    """Check the Windows hidden attribute when available."""
    metadata = metadata if metadata is not None else path.stat()
    return bool(getattr(metadata, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2))


def checksum(path: Path, algorithm: str = ALGORITHM, on_progress: Callable[[int], None] | None = None) -> str:
    if on_progress is None:
        return checksum_with_size(path, algorithm)[0]
    return checksum_with_size(path, algorithm, on_progress)[0]


def checksum_with_size(path: Path, algorithm: str = ALGORITHM,
                       on_progress: Callable[[int], None] | None = None) -> tuple[str, int]:
    before = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"Not a regular non-symlink file: {path}")
    if algorithm not in ALGORITHMS:
        raise ValueError(f"Unsupported algorithm: {algorithm}")
    digest = None if algorithm == "crc32" else hashlib.new(algorithm, usedforsecurity=False)
    crc = 0
    processed = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            if digest is None:
                crc = zlib.crc32(chunk, crc)
            else:
                digest.update(chunk)
            processed += len(chunk)
            if on_progress is not None:
                on_progress(processed)
    after = path.stat(follow_symlinks=False)
    if (not stat.S_ISREG(after.st_mode)
            or (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino)):
        raise OSError(f"File changed while hashing: {path}")
    return (f"{crc:08x}" if digest is None else digest.hexdigest()), after.st_size


@dataclass(frozen=True)
class Rule:
    base: Path
    pattern: str

    def matches(self, path: Path, is_dir: bool) -> bool:
        pattern = self.pattern.replace("\\", "/")
        if pattern.endswith("/"):
            if not is_dir:
                return False
            pattern = pattern.rstrip("/")
        relative = path.relative_to(self.base).as_posix()
        if "/" in pattern:
            return fnmatch.fnmatchcase(relative, pattern.lstrip("/"))
        return fnmatch.fnmatchcase(path.name, pattern)


def local_rules(directory: Path) -> list[Rule]:
    path = directory / IGNORE
    if path.is_symlink():
        raise ValueError(f"Refusing symlink ignore file: {path}")
    if not path.exists():
        return []
    return [Rule(directory, line.strip()) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def walk(root: Path) -> Iterator[tuple[Path, list[tuple[Path, int]]]]:
    """Yield each directory and its eligible direct files, inheriting rules."""
    if is_hidden(root):
        raise ValueError(f"Hidden directories cannot be processed: {root}")
    stack = [(root, [])]
    while stack:
        directory, inherited = stack.pop()
        rules = inherited + local_rules(directory)
        files = []
        children = []
        for path in sorted(directory.iterdir()):
            if is_reserved(path.name):
                continue
            metadata = path.stat(follow_symlinks=False)
            if stat.S_ISLNK(metadata.st_mode) or is_hidden(path, metadata):
                continue
            is_dir = stat.S_ISDIR(metadata.st_mode)
            if any(rule.matches(path, is_dir) for rule in rules):
                continue
            if is_dir:
                children.append(path)
            elif stat.S_ISREG(metadata.st_mode):
                files.append((path, metadata.st_size))
        yield directory, files
        stack.extend((child, rules) for child in reversed(children))


def calculate_file(path: Path, algorithm: str = ALGORITHM,
                   on_progress: Callable[[int], None] | None = None) -> Record:
    if is_reserved(path.name):
        raise ValueError("Metadata files cannot be processed")
    if is_hidden(path):
        raise ValueError("Hidden files cannot be processed")
    records = read_manifest(path.parent)
    record = Record(checksum(path, algorithm, on_progress), algorithm, timestamp())
    records[path.name] = record
    write_manifest(path.parent, records)
    return record


def verify_file(path: Path, cutoff: datetime | None = None,
                on_progress: Callable[[int], None] | None = None) -> str:
    if is_reserved(path.name):
        raise ValueError("Metadata files cannot be processed")
    if is_hidden(path):
        raise ValueError("Hidden files cannot be processed")
    records = read_manifest(path.parent)
    record = records.get(path.name)
    if record is None:
        return "missing"
    if cutoff and record.last_successful_verification_at != "-" and parse_date(record.last_successful_verification_at) >= cutoff:
        return "skipped"
    try:
        digest = checksum(path, record.algorithm, on_progress)
    except FileNotFoundError:
        records[path.name] = with_verification(record, "missing_file")
        write_manifest(path.parent, records)
        return "missing-file"
    except (OSError, ValueError):
        records[path.name] = with_verification(record, "error")
        write_manifest(path.parent, records)
        raise
    if digest != record.digest:
        records[path.name] = with_verification(record, "mismatch")
        write_manifest(path.parent, records)
        return "mismatch"
    records[path.name] = with_verification(record, "ok")
    write_manifest(path.parent, records)
    return "verified"
