"""Command-line interface for checksum_tree."""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TextIO

from . import core


COLORS = {
    "section": "\033[1;35m",
    "heading": "\033[97m",
    "files": "\033[37m",
    "checksum": "\033[94m",
    "pending": "\033[93m",
    "success": "\033[92m",
    "failure": "\033[91m",
}
RESET = "\033[0m"
CONSOLE_DETAIL_LIMIT = 100


def configure_output_encoding() -> None:
    # Redirected Windows streams may otherwise use the system code page.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")


@dataclass
class WorkPlan:
    files: int = 0
    bytes: int = 0


class ManifestCheckpoint:
    """Save completed changes periodically and when leaving a directory."""

    def __init__(self, directory: Path, records: dict[str, core.Record]):
        self.directory = directory
        self.records = records
        self.pending = 0
        self.last_saved = time.monotonic()

    def __enter__(self):
        return self

    def mark_changed(self) -> None:
        self.pending += 1

    def flush(self) -> None:
        if self.pending:
            core.write_manifest(self.directory, self.records)
            self.pending = 0
            self.last_saved = time.monotonic()

    def flush_if_due(self) -> None:
        if self.pending >= 10000 or (self.pending and time.monotonic() - self.last_saved >= 10):
            self.flush()

    def __exit__(self, exc_type, exc_value, traceback):
        self.flush()
        return False


def processing_callback(stats: Statistics, progress: Progress | None):
    previous = 0

    def update(processed: int) -> None:
        nonlocal previous
        stats.processed_bytes += processed - previous
        previous = processed
        if progress is not None and progress.enabled:
            progress.update_file(processed)

    return update


def checksum_with_progress(path: Path, algorithm: str, size: int,
                           progress: Progress | None, stats: Statistics) -> tuple[str, int]:
    if progress is not None:
        progress.start_file(size)
    try:
        result = core.checksum_with_size(path, algorithm, processing_callback(stats, progress))
    except (OSError, ValueError):
        if progress is not None:
            progress.advance(size, completed=False)
        raise
    if progress is not None:
        progress.advance(result[1])
    return result


def format_size_pair(processed: int, total: int) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB")
    unit = 0
    scale = 1
    while total >= scale * 1024 and unit < len(units) - 1:
        scale *= 1024
        unit += 1
    if unit == 0:
        return f"{processed:,} B / {total:,} B"
    return f"{processed / scale:.2f} {units[unit]} / {total / scale:.2f} {units[unit]}"


def format_rate(processed: int, elapsed: float) -> str:
    rate = processed / elapsed if elapsed > 0 else 0.0
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB")
    unit = 0
    while rate >= 1024 and unit < len(units) - 1:
        rate /= 1024
        unit += 1
    return f"{rate:.2f} {units[unit]}/s"


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def enable_cursor_control(stream: TextIO) -> bool:
    if not stream.isatty() or os.environ.get("TERM") == "dumb":
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes
        import msvcrt

        handle = msvcrt.get_osfhandle(stream.fileno())
        mode = ctypes.c_uint32()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
        kernel.SetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        return bool(kernel.GetConsoleMode(handle, ctypes.byref(mode))
                    and kernel.SetConsoleMode(handle, mode.value | 0x0004))
    except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
        return False


class Progress:
    def __init__(self, plan: WorkPlan, stream: TextIO = sys.stderr, started_at: float | None = None):
        self.plan = plan
        self.stream = stream
        self.files = 0
        self.bytes = 0
        self.current_size: int | None = None
        self.current_bytes = 0
        self.current_active = False
        self.started_at = time.monotonic() if started_at is None else started_at
        self.rate_started_at = time.monotonic()
        self.last_draw = 0.0
        self.last_width = 0
        self.rendered = False
        self.enabled = stream.isatty() and plan.files > 0
        self.multiline = self.enabled and enable_cursor_control(stream)
        if self.enabled:
            self.stream.write("\n" + colorize("Progress", "section", supports_color()) + "\n")
            self.draw()

    def fraction(self) -> float:
        if self.plan.bytes:
            in_flight = self.current_bytes if self.current_active else 0
            return min((self.bytes + in_flight) / self.plan.bytes, 1.0)
        return min(self.files / self.plan.files, 1.0) if self.plan.files else 0.0

    def times(self) -> tuple[float, float | None]:
        now = time.monotonic()
        elapsed = max(0.0, now - self.started_at)
        fraction = self.fraction()
        if self.files >= self.plan.files and not self.current_active:
            return elapsed, 0.0
        rate_elapsed = now - self.rate_started_at
        eta = rate_elapsed * (1 - fraction) / fraction if fraction > 0 and rate_elapsed > 0 else None
        return elapsed, eta

    @staticmethod
    def bar_line(label: str, fraction: float, status: str, columns: int) -> str:
        prefix = label + " "
        width = min(72, columns - 1 - len(prefix) - len(status) - 2)
        if width < 1:
            return (prefix + status.strip())[:max(0, columns - 1)]
        filled = int(min(max(fraction, 0.0), 1.0) * width)
        return f"{prefix}[{'#' * filled}{'-' * (width - filled)}]{status}"

    def aligned_bars(self, columns: int) -> tuple[str, str]:
        fraction = self.fraction()
        total_bytes = self.bytes + (self.current_bytes if self.current_active else 0)
        total_size = format_size_pair(total_bytes, self.plan.bytes).split(" / ")
        file_size = (format_size_pair(self.current_bytes, self.current_size).split(" / ")
                     if self.current_size is not None else ("", ""))
        processed_width = max(len(total_size[0]), len(file_size[0]))
        size_width = max(len(total_size[1]), len(file_size[1]))
        count = f"{self.files:,}/{self.plan.files:,} files"
        count_width = len(count)

        def status(percent: str, file_count: str, size: tuple[str, str] | list[str]) -> str:
            return (f" {percent:>7}  {file_count:>{count_width}}  "
                    f"{size[0]:>{processed_width}} / {size[1]:>{size_width}}")

        total_status = status(f"{fraction:.2%}", count, total_size)
        if self.current_size is None:
            part = 0.0
            file_status = status("--", "", file_size)
        else:
            part = (min(self.current_bytes / self.current_size, 1.0)
                    if self.current_size else float(not self.current_active))
            file_status = status(f"{part:.2%}", "", file_size)
        return (self.bar_line("Total", fraction, total_status, columns),
                self.bar_line("File ", part, file_status, columns))

    def draw(self) -> None:
        columns = shutil.get_terminal_size(fallback=(100, 24)).columns
        fraction = self.fraction()
        total_bytes = self.bytes + (self.current_bytes if self.current_active else 0)
        status = (f" {fraction:7.2%}  {self.files:,}/{self.plan.files:,} files  "
                  f"{format_size_pair(total_bytes, self.plan.bytes)}")
        overall = self.bar_line("Total", fraction, status, columns)
        if self.multiline:
            overall, current = self.aligned_bars(columns)
            elapsed, eta = self.times()
            timing = f"Elapsed {format_duration(elapsed)}  ETA {format_duration(eta) if eta is not None else '--:--:--'}"
            timing = timing[:max(0, columns - 1)]
            if self.rendered:
                self.stream.write("\x1b[2A\r")
            self.stream.write(f"\r\x1b[2K{overall}\n\r\x1b[2K{current}\n\r\x1b[2K{timing}")
        else:
            # Keep timing visible when cursor movement is unavailable.
            if columns >= 80:
                elapsed, eta = self.times()
                status += f"  E {format_duration(elapsed)}  ETA {format_duration(eta) if eta is not None else '--:--:--'}"
                if self.current_size is not None:
                    part = (min(self.current_bytes / self.current_size, 1.0)
                            if self.current_size else float(not self.current_active))
                    if columns >= 120:
                        filled = int(part * 6)
                        status += f"  File [{'#' * filled}{'-' * (6 - filled)}] {part:.1%}"
                    else:
                        status += f"  File {part:.1%}"
                overall = self.bar_line("Total", fraction, status, columns)
            padding = max(0, min(self.last_width, columns - 1) - len(overall))
            self.stream.write(f"\r{overall}{' ' * padding}")
            self.last_width = len(overall)
        self.stream.flush()
        self.rendered = True
        self.last_draw = time.monotonic()

    def start_file(self, size: int) -> None:
        self.current_size = size
        self.current_bytes = 0
        self.current_active = True

    def update_file(self, processed: int) -> None:
        self.current_bytes = processed
        if self.enabled and time.monotonic() - self.last_draw >= 0.1:
            self.draw()

    def advance(self, size: int, completed: bool = True) -> None:
        self.files += 1
        self.bytes += size
        if self.current_size is not None and completed:
            self.current_bytes = self.current_size
        self.current_active = False
        if self.enabled and (time.monotonic() - self.last_draw >= 0.1 or self.files >= self.plan.files):
            self.draw()

    def close(self) -> None:
        if self.enabled:
            self.draw()
            self.stream.write("\n")
            self.stream.flush()

def plan_work(root: Path, args: argparse.Namespace, cutoff: datetime | None) -> WorkPlan:
    plan = WorkPlan()
    for directory, files in core.walk(root):
        records = core.read_manifest(directory)
        for path, size in files:
            record = records.get(path.name)
            if args.command == "calculate":
                needed = args.force or record is None
            else:
                needed = record is not None and (
                    not cutoff or record.last_successful_verification_at == "-"
                    or core.parse_date(record.last_successful_verification_at) < cutoff
                )
            if needed:
                plan.files += 1
                plan.bytes += size
    return plan


def supports_color() -> bool:
    if "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb" or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        try:
            import ctypes
            import msvcrt

            handle = msvcrt.get_osfhandle(sys.stdout.fileno())
            mode = ctypes.c_uint32()
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
            kernel.SetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
            return bool(kernel.GetConsoleMode(handle, ctypes.byref(mode))
                        and kernel.SetConsoleMode(handle, mode.value | 0x0004))
        except (AttributeError, OSError, ValueError):
            return False
    return True


def colorize(line: str, color: str, enabled: bool) -> str:
    return f"{COLORS[color]}{line}{RESET}" if enabled else line


def work_mode(args: argparse.Namespace) -> str:
    if args.command == "calculate":
        action = "Recalculate all checksums" if args.force else "Calculate missing checksums"
        return f"{action} ({args.algorithm})"
    if args.command == "calculate-file":
        return f"Calculate file checksum ({args.algorithm})"
    if args.command == "missing":
        return "Count files without checksums"
    if args.command == "orphaned":
        return "Find checksum entries for missing files"
    if args.command == "clean":
        return "Remove checksum entries for missing files"
    if args.command == "verify-file":
        return "Verify file checksum"
    if args.before:
        return f"Verify checksums last verified before {args.before.isoformat()}"
    if args.months:
        return f"Verify checksums last verified over {args.months} month(s) ago"
    return "Verify all checksums"


@dataclass(frozen=True)
class Invocation:
    command: str
    path: str


def format_command(tokens: list[str], windows: bool) -> str:
    if not windows:
        return shlex.join(tokens)

    def quote(value: str) -> str:
        if re.fullmatch(r"[a-zA-Z0-9_./:\\-]+", value):
            return value
        return "'" + value.replace("'", "''") + "'"

    # PowerShell requires the call operator for a quoted executable path.
    executable = "'" + tokens[0].replace("'", "''") + "'"
    return "& " + " ".join([executable, *(quote(token) for token in tokens[1:])])


def describe_invocation(args: argparse.Namespace, arguments: list[str]) -> Invocation:
    if getattr(sys, "frozen", False):
        launcher = [sys.executable]
    elif Path(sys.argv[0]).stem.lower() == "checksum-tree":
        launcher = [str(Path(sys.argv[0]).absolute())]
    else:
        launcher = [sys.executable, "-m", "checksum_tree"]
    path = args.file if args.command in ("calculate-file", "verify-file") else args.directory
    return Invocation(format_command([*launcher, *arguments], os.name == "nt"), str(path))


@dataclass
class Statistics:
    files: int = 0
    with_checksum: int = 0
    to_calculate: int = 0
    calculated: int = 0
    verified: int = 0
    mismatches: int = 0
    errors: int = 0
    missing_files: int = 0
    removed_entries: int = 0
    interrupted: bool = False
    elapsed_seconds: float | None = None
    processed_bytes: int = 0

    def report(self, mode: str | None = None, invocation: Invocation | None = None) -> None:
        enabled = supports_color()
        rows = (
            ("Files", self.files, "files"),
            ("With checksum", self.with_checksum, "checksum"),
            ("Without checksum", self.files - self.with_checksum, "pending"),
            ("To calculate", self.to_calculate, "pending"),
            ("Calculated", self.calculated, "success"),
            ("Verified", self.verified, "success"),
            ("Mismatches", self.mismatches, "failure"),
            ("Errors", self.errors, "failure"),
            ("Missing files", self.missing_files, "pending"),
            ("Removed entries", self.removed_entries, "success"),
        )
        label_width = max(len("Metric"), *(len(label) for label, _, _ in rows))
        count_width = max(len("Count"), *(len(str(count)) for _, count, _ in rows))
        border = f"+{'-' * (label_width + 2)}+{'-' * (count_width + 2)}+"
        print()
        print(colorize("Summary", "section", enabled))
        if self.interrupted:
            print(colorize("Status: Interrupted", "pending", enabled))
        if self.elapsed_seconds is not None:
            print(f"Elapsed: {format_duration(self.elapsed_seconds)}")
            print(f"Average processing speed: {format_rate(self.processed_bytes, self.elapsed_seconds)}")
        if mode is not None:
            print(colorize(f"Mode: {mode}", "heading", enabled))
        if invocation is not None:
            print(f"Command: {invocation.command}")
            print(f"Path: {invocation.path}")
        print(border)
        print(colorize(f"| {'Metric':<{label_width}} | {'Count':>{count_width}} |", "heading", enabled))
        print(border)
        for label, count, color in rows:
            print(colorize(f"| {label:<{label_width}} | {count:>{count_width}} |", color, enabled))
        print(border)

    def count_file(self, has_checksum: bool) -> None:
        self.files += 1
        self.with_checksum += int(has_checksum)


def detail(output: TextIO | None, status: str, path: str = "", message: str = "",
           size: int | None = None) -> None:
    if output is not None:
        print(json.dumps((status, path, "" if size is None else str(size), message), ensure_ascii=False), file=output)


def report_details(output: TextIO, limit: int | None = None, report_path: Path | None = None) -> None:
    enabled = supports_color()
    headers = ("Status", "File", "Size (B)", "Message")
    widths = [len(header) for header in headers]

    def cells(line: str) -> list[str]:
        # Keep each record on one table row, even for unusual filenames.
        return [value.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
                for value in json.loads(line)]

    output.seek(0)
    count = 0
    for line in output:
        count += 1
        if limit is None or count <= limit:
            for index, value in enumerate(cells(line)):
                widths[index] = max(widths[index], len(value))
    if not count:
        return
    border = "+" + "+".join("-" * (width + 2) for width in widths) + "+"

    def row(values: tuple[str, ...] | list[str]) -> str:
        return "| " + " | ".join(
            f"{value:>{width}}" if index == 2 else f"{value:<{width}}"
            for index, (value, width) in enumerate(zip(values, widths))
        ) + " |"

    print()
    print(colorize("Details", "section", enabled))
    print(border)
    print(colorize(row(headers), "heading", enabled))
    print(border)
    output.seek(0)
    colors = {"calculated": "success", "verified": "success", "removed": "success",
              "missing-file": "pending", "missing": "pending",
              "skipped": "pending", "mismatch": "failure", "error": "failure"}
    for index, line in enumerate(output):
        if limit is not None and index >= limit:
            break
        values = cells(line)
        print(colorize(row(values), colors.get(values[0], "files"), enabled))
    print(border)
    if limit is not None and count > limit:
        print(f"Showing {limit:,} of {count:,} detail rows.")
        print(f"Remaining rows: {count - limit:,}")
        if report_path is not None:
            print(f"Full report: {report_path}")
        else:
            print("Full report could not be saved.")


def date_argument(value: str):
    try:
        return core.parse_date(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def positive_integer(value: str) -> int:
    try:
        result = int(value)
        if result < 1:
            raise ValueError
        return result
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Enter a positive integer") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Recursive file checksums")
    parser.add_argument("-v", "--verbose", action="store_true", help="Show file-level details")
    commands = parser.add_subparsers(dest="command", required=True)
    calculate = commands.add_parser("calculate", help="Calculate missing checksums")
    calculate.add_argument("directory", type=Path)
    calculate.add_argument("-f", "--force", action="store_true", help="Recalculate all checksums")
    calculate.add_argument("-a", "--algorithm", choices=core.ALGORITHMS, default=core.ALGORITHM,
                           help="Algorithm for new checksums (default: sha256)")
    missing = commands.add_parser(
        "missing",
        help="Count files without checksums",
        description="Count files without checksums. Use --verbose to list their paths.",
    )
    missing.add_argument("directory", type=Path)
    orphaned = commands.add_parser("orphaned", help="Find entries whose files no longer exist")
    orphaned.add_argument("directory", type=Path)
    clean = commands.add_parser("clean", help="Remove entries whose files no longer exist")
    clean.add_argument("directory", type=Path)
    verify = commands.add_parser("verify", help="Verify existing checksums")
    verify.add_argument("directory", type=Path)
    cutoff = verify.add_mutually_exclusive_group()
    cutoff.add_argument("--before", type=date_argument, help="Verify files last verified before an ISO date")
    cutoff.add_argument("--months", type=positive_integer, help="Verify files last verified over N months ago")
    for command, help_text in (("calculate-file", "Recalculate one file's checksum"),
                               ("verify-file", "Verify one file")):
        single = commands.add_parser(command, help=help_text)
        single.add_argument("file", type=Path)
        if command == "calculate-file":
            single.add_argument("-a", "--algorithm", choices=core.ALGORITHMS, default=core.ALGORITHM,
                                help="Checksum algorithm (default: sha256)")
    for subparser in (calculate, missing, orphaned, clean, verify, *(
            commands.choices[name] for name in ("calculate-file", "verify-file"))):
        subparser.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS,
                               help="Show file-level details")
    return parser


def process_tree(args: argparse.Namespace, stats: Statistics, details: TextIO | None) -> int:
    root = args.directory.absolute()
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Invalid directory: {root}")
    cutoff = None
    if args.command == "verify":
        cutoff = core.months_ago(args.months) if args.months else args.before
    started_at = time.monotonic()
    progress = (Progress(plan_work(root, args, cutoff), started_at=started_at)
                if args.command in ("calculate", "verify") else None)
    try:
        return process_planned(args, stats, details, root, cutoff, progress)
    finally:
        if progress is not None:
            progress.close()


def process_planned(args: argparse.Namespace, stats: Statistics, details: TextIO | None,
                    root: Path, cutoff: datetime | None, progress: Progress | None) -> int:
    failed = False
    for directory, files in core.walk(root):
        records = core.read_manifest(directory)
        with ManifestCheckpoint(directory, records) as checkpoint:
            if args.command in ("orphaned", "clean", "verify", "calculate"):
                absent = []
                scanned_names = {path.name for path, _ in files}
                for name in list(records):
                    if name in scanned_names:
                        continue
                    path = directory / name
                    try:
                        path.lstat()
                    except FileNotFoundError:
                        stats.missing_files += 1
                        if args.command == "clean":
                            absent.append(name)
                        else:
                            detail(details, "missing-file", str(path))
                            if args.command == "verify":
                                records[name] = core.with_verification(records[name], "missing_file")
                                checkpoint.mark_changed()
                                failed = True
                    except OSError as exc:
                        stats.errors += 1
                        detail(details, "error", str(path), str(exc))
                        failed = True
                if absent:
                    for name in absent:
                        del records[name]
                    core.write_manifest(directory, records)
                    stats.removed_entries += len(absent)
                    for name in absent:
                        detail(details, "removed", str(directory / name))
                if args.command in ("orphaned", "clean"):
                    for path, _ in files:
                        stats.count_file(path.name in records)
                    continue
            for path, size in files:
                record = records.get(path.name)
                stats.count_file(record is not None)
                if args.command == "missing":
                    if record is None:
                        detail(details, "missing", str(path), size=size)
                    continue
                try:
                    if args.command == "calculate":
                        if record is not None and not args.force:
                            continue
                        stats.to_calculate += 1
                        digest, size = checksum_with_progress(path, args.algorithm, size, progress, stats)
                        records[path.name] = core.Record(digest, args.algorithm, core.timestamp())
                        checkpoint.mark_changed()
                        stats.calculated += 1
                        detail(details, "calculated", str(path), size=size)
                    elif record is None:
                        detail(details, "missing", str(path), size=size)
                        failed = True
                    elif (cutoff and record.last_successful_verification_at != "-"
                          and core.parse_date(record.last_successful_verification_at) >= cutoff):
                        detail(details, "skipped", str(path), size=size)
                        continue
                    else:
                        digest, size = checksum_with_progress(path, record.algorithm, size, progress, stats)
                        if digest != record.digest:
                            records[path.name] = core.with_verification(record, "mismatch")
                            checkpoint.mark_changed()
                            stats.mismatches += 1
                            detail(details, "mismatch", str(path), size=size)
                            failed = True
                        else:
                            records[path.name] = core.with_verification(record, "ok")
                            checkpoint.mark_changed()
                            stats.verified += 1
                            detail(details, "verified", str(path), size=size)
                except (OSError, ValueError) as exc:
                    status = "missing_file" if isinstance(exc, FileNotFoundError) else "error"
                    if args.command == "verify" and record is not None:
                        records[path.name] = core.with_verification(record, status)
                        checkpoint.mark_changed()
                    if args.command == "verify" and status == "missing_file":
                        stats.missing_files += 1
                        detail(details, "missing-file", str(path), str(exc), size=size)
                    else:
                        stats.errors += 1
                        detail(details, "error", str(path), str(exc), size=size)
                    failed = True
                checkpoint.flush_if_due()
            if args.command == "calculate" and not (directory / core.MANIFEST).exists():
                checkpoint.mark_changed()
    return int(failed)


def run_file_with_progress(size: int | None, operation, stats: Statistics):
    if size is None:
        return operation(None)
    progress = Progress(WorkPlan(files=1, bytes=size))
    progress.start_file(size)
    try:
        result = operation(processing_callback(stats, progress))
        progress.advance(size)
        return result
    except (OSError, ValueError):
        progress.advance(size, completed=False)
        raise
    finally:
        progress.close()


def execute(args: argparse.Namespace, stats: Statistics, details: TextIO) -> int:
    if args.command in ("calculate-file", "verify-file"):
        path = args.file.absolute()
        if path.is_symlink() or (not path.is_file() and (args.command != "verify-file" or path.exists())):
            raise ValueError(f"Invalid file: {path}")
        size = path.stat().st_size if path.exists() else None
        record = core.read_manifest(path.parent).get(path.name)
        stats.count_file(record is not None)
        if args.command == "calculate-file":
            stats.to_calculate += 1
            run_file_with_progress(size, lambda callback: core.calculate_file(path, args.algorithm, callback), stats)
            stats.calculated += 1
            detail(details, "calculated", str(path), size=size)
            return 0
        result = run_file_with_progress(size if record is not None else None,
                                        lambda callback: core.verify_file(path, on_progress=callback), stats)
        stats.verified += int(result == "verified")
        stats.mismatches += int(result == "mismatch")
        stats.missing_files += int(result == "missing-file")
        detail(details, result, str(path), size=size)
        return 0 if result == "verified" else 1
    return process_tree(args, stats, details)


def save_output(args: argparse.Namespace, stats: Statistics, details: TextIO, started: datetime,
                invocation: Invocation) -> Path | None:
    target = args.file.absolute().parent if args.command in ("calculate-file", "verify-file") else args.directory.absolute()
    if not target.is_dir() or target.is_symlink() or core.is_hidden(target):
        return
    stem = f"checksum_tree_output_{started.strftime('%Y%m%d_%H%M%S_%fZ')}"
    suffix = 0
    while True:
        path = target / f"{stem}{f'_{suffix}' if suffix else ''}.txt"
        try:
            handle = path.open("x", encoding="utf-8", newline="\n")
            break
        except FileExistsError:
            suffix += 1
    try:
        with handle:
            with redirect_stdout(handle):
                stats.report(work_mode(args), invocation)
                report_details(details)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def main(argv: list[str] | None = None) -> int:
    configure_output_encoding()
    arguments = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(arguments)
    invocation = describe_invocation(args, arguments)
    started = datetime.now(core.UTC)
    stats = Statistics()
    with tempfile.SpooledTemporaryFile(max_size=1024 * 1024, mode="w+", encoding="utf-8") as details:
        fatal_error = False
        task_started = time.monotonic()
        try:
            result = execute(args, stats, details)
        except KeyboardInterrupt:
            stats.interrupted = True
            result = 130
        except (OSError, ValueError, OverflowError) as exc:
            stats.errors += 1
            fatal_error = True
            detail(details, "error", message=str(exc))
            result = 2
        stats.elapsed_seconds = time.monotonic() - task_started
        report_path = None
        try:
            report_path = save_output(args, stats, details, started, invocation)
        except (OSError, ValueError) as exc:
            stats.errors += 1
            fatal_error = True
            detail(details, "error", message=f"Could not save output: {exc}")
            result = 2
        stats.report(work_mode(args), invocation)
        if args.verbose:
            report_details(details, limit=CONSOLE_DETAIL_LIMIT, report_path=report_path)
        elif fatal_error:
            print("error: operation could not be completed")
        return result
