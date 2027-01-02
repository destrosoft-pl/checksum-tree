import contextlib
import hashlib
import io
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from checksum_tree import core
from checksum_tree.cli import (
    ManifestCheckpoint, Progress, Statistics, WorkPlan, build_parser, configure_output_encoding, detail,
    format_command, format_rate, format_size_pair, plan_work, processing_callback,
)
from checksum_tree.cli import main
from checksum_tree.exe_entry import context_arguments, run


class ChecksumTreeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def put(self, name, content="data"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def run_cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = main([str(arg) for arg in args])
        return code, output.getvalue()

    def test_inheritance_and_per_directory_manifests(self):
        self.put(core.IGNORE, "*.tmp\ncache/\n")
        self.put("a/checksum_tree_ignore.txt", "*.bak\n")
        for name in ("root file.txt", "a/ok.txt", "a/sub/ok.txt", "b/file.bak",
                     "a/no.bak", "a/sub/no.bak", "a/sub/no.tmp", "cache/file.txt"):
            self.put(name)
        self.assertEqual(self.run_cli("calculate", self.root)[0], 0)
        self.assertEqual(set(core.read_manifest(self.root)), {"root file.txt"})
        self.assertEqual(set(core.read_manifest(self.root / "a")), {"ok.txt"})
        self.assertEqual(set(core.read_manifest(self.root / "a/sub")), {"ok.txt"})
        self.assertEqual(set(core.read_manifest(self.root / "b")), {"file.bak"})
        self.assertFalse((self.root / "cache" / core.MANIFEST).exists())
        self.assertEqual(self.run_cli("missing", self.root)[0], 0)

    def test_hidden_files_are_excluded(self):
        hidden = self.put("hidden.txt")
        self.put("visible.txt")
        with patch.object(core, "is_hidden", side_effect=lambda path, metadata=None: path.name == "hidden.txt"):
            self.assertEqual(self.run_cli("calculate", self.root)[0], 0)
            self.assertEqual(set(core.read_manifest(self.root)), {"visible.txt"})
            self.assertEqual(self.run_cli("calculate-file", hidden)[0], 2)
            self.assertEqual(self.run_cli("verify-file", hidden)[0], 2)

    def test_hidden_directories_are_not_scanned(self):
        self.put("hidden/inside.txt")
        self.put("visible/inside.txt")
        with patch.object(core, "is_hidden", side_effect=lambda path, metadata=None: path.name == "hidden"):
            self.assertEqual(self.run_cli("calculate", self.root)[0], 0)
            self.assertFalse((self.root / "hidden" / core.MANIFEST).exists())
            self.assertTrue((self.root / "visible" / core.MANIFEST).exists())
            self.assertEqual(self.run_cli("calculate", self.root / "hidden")[0], 2)

    def test_incremental_recalculate_and_verify(self):
        file = self.put("a.txt", "abc")
        self.run_cli("calculate", self.root)
        original = core.read_manifest(self.root)["a.txt"]
        self.assertEqual(original.digest, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(original.last_successful_verification_at, "-")
        file.write_text("changed", encoding="utf-8")
        self.put("b.txt")
        self.assertNotIn("b.txt", self.run_cli("missing", self.root)[1])
        self.assertIn("b.txt", self.run_cli("missing", self.root, "--verbose")[1])
        self.run_cli("calculate", self.root)
        self.assertEqual(core.read_manifest(self.root)["a.txt"], original)
        self.assertEqual(self.run_cli("verify-file", file)[0], 1)
        mismatch = core.read_manifest(self.root)["a.txt"]
        self.assertEqual(mismatch.last_successful_verification_at, "-")
        self.assertEqual(mismatch.last_verification_status, "mismatch")
        self.assertNotEqual(mismatch.last_verification_attempt_at, "-")
        self.run_cli("calculate", self.root, "--force")
        self.assertEqual(self.run_cli("verify", self.root)[0], 0)
        self.assertNotEqual(core.read_manifest(self.root)["a.txt"].last_successful_verification_at, "-")
        self.assertEqual(core.read_manifest(self.root)["a.txt"].last_verification_status, "ok")

    def test_single_file_preserves_other_records(self):
        first = self.put("one")
        self.put("two")
        self.run_cli("calculate", self.root)
        other = core.read_manifest(self.root)["two"]
        first.write_text("new", encoding="utf-8")
        self.assertEqual(self.run_cli("calculate-file", first)[0], 0)
        self.assertEqual(self.run_cli("verify-file", first)[0], 0)
        self.assertEqual(core.read_manifest(self.root)["two"], other)

    def test_all_algorithms_and_mixed_verification(self):
        data = b"abc"
        expected = {
            "crc32": "352441c2",
            "md5": "900150983cd24fb0d6963f7d28e17f72",
            "sha256": hashlib.sha256(data).hexdigest(),
            "blake2b": hashlib.blake2b(data).hexdigest(),
            "sha512": hashlib.sha512(data).hexdigest(),
            "sha3_512": hashlib.sha3_512(data).hexdigest(),
        }
        for algorithm, digest in expected.items():
            path = self.put(f"{algorithm}.bin", "abc")
            self.assertEqual(core.checksum(path, algorithm), digest)
            self.assertEqual(self.run_cli("calculate-file", path, "--algorithm", algorithm)[0], 0)
        records = core.read_manifest(self.root)
        for algorithm, digest in expected.items():
            self.assertEqual(records[f"{algorithm}.bin"].digest, digest)
            self.assertEqual(records[f"{algorithm}.bin"].algorithm, algorithm)
        self.assertEqual(self.run_cli("verify", self.root)[0], 0)
        self.put("crc32.bin", "changed")
        self.assertEqual(self.run_cli("verify-file", self.root / "crc32.bin")[0], 1)

    def test_algorithm_selection_respects_incremental_mode(self):
        self.put("one")
        self.run_cli("calculate", self.root, "--algorithm", "md5")
        self.put("two")
        self.run_cli("calculate", self.root, "--algorithm", "sha512")
        records = core.read_manifest(self.root)
        self.assertEqual(records["one"].algorithm, "md5")
        self.assertEqual(records["two"].algorithm, "sha512")
        self.run_cli("calculate", self.root, "--force", "--algorithm", "sha3_512")
        self.assertEqual({r.algorithm for r in core.read_manifest(self.root).values()}, {"sha3_512"})

    def test_invalid_algorithm_or_digest_length_is_rejected(self):
        self.put(core.MANIFEST, ",".join(core.CSV_FIELDS) + "\na,abcd,crc32,-,-,-,-\n")
        self.assertEqual(self.run_cli("verify", self.root)[0], 2)

    def test_last_verification_status_preserves_last_success_on_failure(self):
        file = self.put("file.txt", "original")
        self.run_cli("calculate", self.root)
        with patch.object(core, "timestamp", return_value="2020-01-01T00:00:00Z"):
            self.assertEqual(self.run_cli("verify-file", file)[0], 0)
        original = core.read_manifest(self.root)[file.name]
        self.assertEqual(original.last_verification_status, "ok")
        file.write_text("changed", encoding="utf-8")
        with patch.object(core, "timestamp", return_value="2021-01-01T00:00:00Z"):
            self.assertEqual(self.run_cli("verify-file", file)[0], 1)
        failed = core.read_manifest(self.root)[file.name]
        self.assertEqual(failed.digest, original.digest)
        self.assertEqual(failed.last_successful_verification_at, "2020-01-01T00:00:00Z")
        self.assertEqual(failed.last_verification_attempt_at, "2021-01-01T00:00:00Z")
        self.assertEqual(failed.last_verification_status, "mismatch")
        with patch.object(core, "checksum_with_size", side_effect=OSError("read failed")):
            self.assertEqual(self.run_cli("verify-file", file)[0], 2)
        self.assertEqual(core.read_manifest(self.root)[file.name].last_verification_status, "error")
        file.unlink()
        self.assertEqual(self.run_cli("verify", self.root)[0], 1)
        missing = core.read_manifest(self.root)[file.name]
        self.assertEqual(missing.last_verification_status, "missing_file")
        self.assertEqual(missing.last_successful_verification_at, original.last_successful_verification_at)

    def test_old_csv_schema_is_rejected_without_conversion(self):
        old = 'filename,checksum,algorithm,calculated_at,verified_at\n'
        path = self.put(core.MANIFEST, old)
        self.assertEqual(self.run_cli("calculate", self.root)[0], 2)
        self.assertEqual(path.read_text(encoding="utf-8"), old)

    def test_cutoffs_and_never_verified(self):
        for name in ("old", "new", "never"):
            self.put(name)
        self.run_cli("calculate", self.root)
        records = core.read_manifest(self.root)
        from dataclasses import replace
        records["old"] = replace(records["old"], last_successful_verification_at="2000-01-01T00:00:00Z")
        records["new"] = replace(records["new"], last_successful_verification_at="2099-01-01T00:00:00Z")
        core.write_manifest(self.root, records)
        code, output = self.run_cli("verify", self.root, "--before", "2020-01-01", "--verbose")
        self.assertEqual(code, 0)
        self.assertIn("old", output)
        self.assertIn("never", output)
        for result in (output, self.run_cli("verify", self.root, "--months", "1", "--verbose")[1]):
            self.assertTrue(any("skipped" in line and str(self.root / "new") in line
                                for line in result.splitlines()))
        self.assertEqual(core.months_ago(1, datetime(2024, 3, 31, tzinfo=core.UTC)).day, 29)

    def test_invalid_manifest_is_not_overwritten(self):
        manifest = self.put(core.MANIFEST, "broken")
        self.put("file")
        self.assertEqual(self.run_cli("calculate", self.root)[0], 2)
        self.assertEqual(manifest.read_text(encoding="utf-8"), "broken")

    def test_missing_verification_does_not_create_checksum(self):
        self.put("file")
        self.assertEqual(self.run_cli("verify", self.root)[0], 1)
        self.assertFalse((self.root / core.MANIFEST).exists())

    def test_summary_and_verbose_output(self):
        self.put("existing.txt")
        self.run_cli("calculate", self.root)
        self.put("new.txt")
        code, output = self.run_cli("calculate", self.root)
        self.assertEqual(code, 0)
        self.assertNotIn("new.txt", output)
        self.assertRegex(output, r"\| Files\s+\|\s+2 \|")
        self.assertRegex(output, r"\| With checksum\s+\|\s+1 \|")
        self.assertRegex(output, r"\| To calculate\s+\|\s+1 \|")
        self.assertRegex(output, r"\| Calculated\s+\|\s+1 \|")
        verbose_output = self.run_cli("--verbose", "verify", self.root)[1]
        self.assertIn("new.txt", verbose_output)
        self.assertIn("Size (B)", verbose_output)
        self.assertRegex(verbose_output, r"\|\s*4 \|")
        self.assertLess(verbose_output.index("Summary"), verbose_output.index("new.txt"))
        self.assertLess(verbose_output.rindex("+------------------+"), verbose_output.index("new.txt"))
        self.assertLess(verbose_output.index("Details"), verbose_output.index("new.txt"))
        self.assertRegex(self.run_cli("verify", self.root)[1], r"\| Verified\s+\|\s+2 \|")

    def test_summary_colors(self):
        for enabled in (False, True):
            output = io.StringIO()
            with patch("checksum_tree.cli.supports_color", return_value=enabled):
                with contextlib.redirect_stdout(output):
                    Statistics(files=2, verified=1).report()
            self.assertEqual("\033[" in output.getvalue(), enabled)
            self.assertIn("Verified", output.getvalue())

    def test_section_headings_use_distinct_color(self):
        self.put("file.txt")
        with patch("checksum_tree.cli.supports_color", return_value=True):
            _, output = self.run_cli("calculate", self.root, "--verbose")
        self.assertIn("\033[1;35mSummary\033[0m", output)
        self.assertIn("\033[1;35mDetails\033[0m", output)
        self.assertTrue(output.startswith("\n\033[1;35mSummary"))
        self.assertIn("\n\n\033[1;35mDetails", output)
        self.assertIn("\033[97mMode:", output)

    def test_summary_includes_command_and_path_in_console_and_report(self):
        directory = self.root / "data folder"
        directory.mkdir()
        code, output = self.run_cli("verify", directory, "--before", "2020-01-01", "--verbose")
        self.assertEqual(code, 0)
        self.assertIn("Command: ", output)
        self.assertIn("verify", output)
        self.assertIn("--before 2020-01-01 --verbose", output)
        self.assertIn(f"Path: {directory}", output)
        report = next(directory.glob("checksum_tree_output_*.txt")).read_text(encoding="utf-8")
        for line in output.splitlines():
            if line.startswith(("Command: ", "Path: ")):
                self.assertIn(line, report)

    def test_command_formatting_quotes_powershell_arguments(self):
        command = format_command([r"C:\Program Files\tool.exe", "calculate", "D:/My O'Brien/$data", "-f"], True)
        self.assertEqual(command, "& 'C:\\Program Files\\tool.exe' calculate 'D:/My O''Brien/$data' -f")
        self.assertEqual(format_command(["tool", "a b"], False), "tool 'a b'")

    def test_single_file_summary_shows_file_path(self):
        path = self.put("a file.txt")
        code, output = self.run_cli("calculate-file", path, "--algorithm", "crc32")
        self.assertEqual(code, 0)
        self.assertIn(f"Path: {path}", output)
        self.assertIn("--algorithm crc32", output)

    def test_verbose_omits_empty_details_table(self):
        self.put("file.txt")
        self.run_cli("calculate", self.root)
        code, output = self.run_cli("calculate", self.root, "--verbose")
        self.assertEqual(code, 0)
        self.assertIn("Summary", output)
        self.assertNotIn("Details", output)

    def test_output_file_contains_details_without_verbose(self):
        self.put("file.txt", "abc")
        code, console = self.run_cli("calculate", self.root)
        self.assertEqual(code, 0)
        self.assertNotIn("file.txt", console)
        logs = list(self.root.glob("checksum_tree_output_*.txt"))
        self.assertEqual(len(logs), 1)
        first_log = logs[0]
        log = first_log.read_text(encoding="utf-8")
        self.assertIn("Summary", log)
        self.assertIn("Details", log)
        self.assertIn("file.txt", log)
        self.assertNotIn("\033[", log)
        self.assertEqual(self.run_cli("missing", self.root)[0], 0)
        logs = list(self.root.glob("checksum_tree_output_*.txt"))
        self.assertEqual(len(logs), 2)
        self.assertEqual(first_log.read_text(encoding="utf-8"), log)
        self.assertEqual(set(core.read_manifest(self.root)), {"file.txt"})
        self.assertTrue(all(core.is_reserved(path.name) for path in logs))

    def test_detail_uses_supplied_size_without_stat(self):
        output = io.StringIO()
        with patch.object(Path, "stat", side_effect=AssertionError("Unexpected stat")):
            detail(output, "verified", "file.txt", size=123)
        self.assertIn('"123"', output.getvalue())

    def test_redirected_output_supports_unicode(self):
        buffer = io.BytesIO()
        stream = io.TextIOWrapper(buffer, encoding="cp1250")
        try:
            with patch("sys.stdout", stream), patch("sys.stderr", stream):
                configure_output_encoding()
                print("file " + chr(0x1f680) + chr(0x301))
                stream.flush()
            self.assertEqual(buffer.getvalue().decode("utf-8").strip(), "file " + chr(0x1f680) + chr(0x301))
        finally:
            stream.detach()

    def test_progress_plan_counts_only_work_and_uses_bytes(self):
        self.put("a.txt", "abc")
        self.run_cli("calculate", self.root)
        self.put("b.txt", "12345")
        parser = build_parser()
        plan = plan_work(self.root, parser.parse_args(["calculate", str(self.root)]), None)
        self.assertEqual((plan.files, plan.bytes), (1, 5))
        forced = plan_work(self.root, parser.parse_args(["calculate", str(self.root), "-f"]), None)
        self.assertEqual((forced.files, forced.bytes), (2, 8))
        verify = plan_work(self.root, parser.parse_args(["verify", str(self.root)]), None)
        self.assertEqual((verify.files, verify.bytes), (1, 3))

    def test_interrupted_calculation_is_saved_and_resumes(self):
        for name in ("a.txt", "b.txt", "c.txt"):
            self.put(name)
        checksum = core.checksum_with_size

        def interrupt_second(path, algorithm, on_progress=None):
            if path.name == "b.txt":
                raise KeyboardInterrupt
            return checksum(path, algorithm, on_progress)

        with patch.object(core, "checksum_with_size", side_effect=interrupt_second):
            code, output = self.run_cli("calculate", self.root)
        self.assertEqual(code, 130)
        self.assertIn("Status: Interrupted", output)
        self.assertEqual(set(core.read_manifest(self.root)), {"a.txt"})
        with patch.object(core, "checksum_with_size", wraps=checksum) as hashed:
            self.assertEqual(self.run_cli("calculate", self.root)[0], 0)
        self.assertEqual([call.args[0].name for call in hashed.call_args_list], ["b.txt", "c.txt"])
        self.assertEqual(set(core.read_manifest(self.root)), {"a.txt", "b.txt", "c.txt"})
        reports = list(self.root.glob("checksum_tree_output_*.txt"))
        self.assertTrue(any("Status: Interrupted" in p.read_text(encoding="utf-8") for p in reports))

    def test_interrupted_verification_is_saved(self):
        for name in ("a.txt", "b.txt"):
            self.put(name)
        self.run_cli("calculate", self.root)
        checksum = core.checksum_with_size

        def interrupt_second(path, algorithm, on_progress=None):
            if path.name == "b.txt":
                raise KeyboardInterrupt
            return checksum(path, algorithm, on_progress)

        with patch.object(core, "checksum_with_size", side_effect=interrupt_second):
            self.assertEqual(self.run_cli("verify", self.root)[0], 130)
        records = core.read_manifest(self.root)
        self.assertEqual(records["a.txt"].last_verification_status, "ok")
        self.assertEqual(records["b.txt"].last_verification_status, "-")
        with patch.object(core, "checksum_with_size", wraps=checksum) as hashed:
            self.assertEqual(self.run_cli("verify", self.root, "--months", "3")[0], 0)
        self.assertEqual([call.args[0].name for call in hashed.call_args_list], ["b.txt"])

    def test_checkpoint_saves_before_directory_completion(self):
        path = self.put("a.txt")
        records = {path.name: core.Record(core.checksum(path), "sha256", core.timestamp())}
        with ManifestCheckpoint(self.root, records) as checkpoint:
            checkpoint.mark_changed()
            checkpoint.last_saved -= 11
            checkpoint.flush_if_due()
            self.assertEqual(set(core.read_manifest(self.root)), {"a.txt"})

    def test_interrupted_atomic_write_preserves_previous_manifest(self):
        self.put("a.txt")
        self.run_cli("calculate", self.root)
        original = (self.root / core.MANIFEST).read_bytes()
        with patch.object(core.os, "replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                core.write_manifest(self.root, {})
        self.assertEqual((self.root / core.MANIFEST).read_bytes(), original)
        self.assertFalse(list(self.root.glob(".checksum_tree_*.tmp")))
        self.assertTrue(core.is_reserved(".checksum_tree_ab123456.tmp"))

    def test_progress_handles_empty_files(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        terminal = Terminal()
        progress = Progress(WorkPlan(files=2, bytes=0), terminal)
        progress.advance(0)
        progress.advance(0)
        progress.close()
        self.assertIn("Progress", terminal.getvalue())
        self.assertEqual(terminal.getvalue().count("Progress"), 1)
        self.assertIn("100.00%", terminal.getvalue())
        self.assertIn("2/2 files", terminal.getvalue())

    def test_progress_bar_uses_available_terminal_width(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        terminal = Terminal()
        with patch("checksum_tree.cli.enable_cursor_control", return_value=False), \
             patch("checksum_tree.cli.shutil.get_terminal_size") as terminal_size:
            terminal_size.return_value.columns = 100
            progress = Progress(WorkPlan(files=1000, bytes=1000), terminal)
            progress.advance(333)
            progress.draw()
            terminal_size.return_value.columns = 45
            progress.draw()
        lines = terminal.getvalue().split("\r")[1:]
        self.assertIn("33.30%", lines[1])
        self.assertIn("333 B / 1,000 B", lines[1])
        self.assertGreater(len(lines[1].split("]")[0]), 10)
        self.assertLessEqual(len(lines[2]), 44)

    def test_hashing_reports_chunk_progress(self):
        path = self.root / "large.bin"
        path.write_bytes(b"a" * (1024 * 1024 + 17))
        updates = []
        digest, size = core.checksum_with_size(path, "sha256", updates.append)
        self.assertEqual(updates, [1024 * 1024, 1024 * 1024 + 17])
        self.assertEqual(size, updates[-1])
        self.assertEqual(digest, core.checksum(path))

    def test_live_file_progress_eta_and_elapsed(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        terminal = Terminal()
        with patch("checksum_tree.cli.enable_cursor_control", return_value=True), \
             patch("checksum_tree.cli.shutil.get_terminal_size") as columns, \
             patch("checksum_tree.cli.time.monotonic", return_value=100.0) as clock:
            columns.return_value.columns = 120
            progress = Progress(WorkPlan(files=2, bytes=1000), terminal)
            progress.start_file(800)
            clock.return_value = 110.0
            progress.update_file(400)
            self.assertEqual(progress.fraction(), 0.4)
            self.assertEqual(progress.times(), (10.0, 15.0))
            self.assertIn("File ", terminal.getvalue())
            self.assertIn("Elapsed 00:00:10  ETA 00:00:15", terminal.getvalue())
            progress.advance(800)
            progress.start_file(200)
            progress.update_file(200)
            progress.advance(200)
            self.assertEqual(progress.times()[1], 0.0)
            progress.close()

    def test_average_processing_speed(self):
        self.assertEqual(format_rate(2048, 2), "1.00 KiB/s")
        self.assertEqual(format_rate(123, 0), "0.00 B/s")
        stats = Statistics(elapsed_seconds=2)
        update = processing_callback(stats, None)
        update(1024)
        update(2048)
        self.assertEqual(stats.processed_bytes, 2048)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            stats.report()
        self.assertIn("Average processing speed: 1.00 KiB/s", output.getvalue())

    def test_summary_includes_elapsed_time(self):
        self.put("a.txt")
        _, output = self.run_cli("calculate", self.root)
        self.assertIn("Elapsed: ", output)
        self.assertIn("Average processing speed: ", output)
        report = next(self.root.glob("checksum_tree_output_*.txt")).read_text(encoding="utf-8")
        self.assertIn("Elapsed: ", report)
        self.assertIn("Average processing speed: ", report)

    def test_progress_bars_align_indicators(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        with patch("checksum_tree.cli.enable_cursor_control", return_value=True):
            progress = Progress(WorkPlan(files=448, bytes=137 * 1024**3), Terminal())
            progress.files = 28
            progress.bytes = 38 * 1024**3
            progress.start_file(19 * 1024**2)
            progress.current_bytes = 4 * 1024**2
            for columns in (45, 80, 120, 200):
                total, current = progress.aligned_bars(columns)
                self.assertEqual(len(total), len(current))
                self.assertLessEqual(len(total), columns - 1)
                self.assertEqual(total.find("["), current.find("["))
                self.assertEqual(total.find("]"), current.find("]"))
                if "]" in total:
                    self.assertEqual(total.find("%"), current.find("%"))
                    self.assertEqual(total.rfind(" / "), current.rfind(" / "))

    def test_progress_size_pair_uses_consistent_units(self):
        self.assertEqual(format_size_pair(0, 0), "0 B / 0 B")
        self.assertEqual(format_size_pair(512, 1024), "0.50 KiB / 1.00 KiB")
        self.assertEqual(format_size_pair(3 * 1024**3, 10 * 1024**3), "3.00 GiB / 10.00 GiB")

    def test_console_detail_limit_does_not_limit_log(self):
        for name in ("alpha.txt", "beta.txt", "gamma.txt"):
            self.put(name)
        self.run_cli("calculate", self.root)
        with patch("checksum_tree.cli.CONSOLE_DETAIL_LIMIT", 2):
            code, console = self.run_cli("verify", self.root, "--verbose")
        self.assertEqual(code, 0)
        self.assertIn("Showing 2 of 3 detail rows.", console)
        self.assertIn("Remaining rows: 1", console)
        self.assertNotIn("gamma.txt", console)
        report = next(path for path in self.root.glob("checksum_tree_output_*.txt")
                      if "Verify all checksums" in path.read_text(encoding="utf-8"))
        self.assertIn("gamma.txt", report.read_text(encoding="utf-8"))
        self.assertIn(str(report), console)

    def test_orphaned_and_clean_only_remove_absent_files(self):
        gone = self.put("gone.txt")
        excluded = self.put("keep.tmp")
        self.put("present.txt")
        self.run_cli("calculate", self.root)
        gone.unlink()
        self.put(core.IGNORE, "*.tmp\n")
        code, output = self.run_cli("calculate", self.root, "--verbose")
        self.assertEqual(code, 0)
        self.assertRegex(output, r"\| Missing files\s+\|\s+1 \|")
        self.assertIn("missing-file", output)
        self.assertIn("gone.txt", core.read_manifest(self.root))
        code, output = self.run_cli("orphaned", self.root, "--verbose")
        self.assertEqual(code, 0)
        self.assertIn("gone.txt", output)
        self.assertNotIn("keep.tmp", output)
        self.assertIn("gone.txt", core.read_manifest(self.root))
        code, output = self.run_cli("verify", self.root, "--verbose")
        self.assertEqual(code, 1)
        self.assertRegex(output, r"\| Missing files\s+\|\s+1 \|")
        self.assertRegex(output, r"\| Files\s+\|\s+1 \|")
        self.assertIn("missing-file", output)
        self.assertIn("gone.txt", output)
        self.assertIn("gone.txt", core.read_manifest(self.root))
        self.assertEqual(self.run_cli("clean", self.root)[0], 0)
        self.assertEqual(set(core.read_manifest(self.root)), {"keep.tmp", "present.txt"})
        self.assertTrue(excluded.exists())

    def test_summary_mode_reflects_options(self):
        cases = (
            (("calculate", self.root, "-a", "crc32", "-f"), "Mode: Recalculate all checksums (crc32)"),
            (("calculate", self.root), "Mode: Calculate missing checksums (sha256)"),
            (("verify", self.root, "--months", "6"), "Mode: Verify checksums last verified over 6 month(s) ago"),
            (("verify", self.root, "--before", "2020-01-01"), "Mode: Verify checksums last verified before 2020-01-01"),
            (("missing", self.root), "Mode: Count files without checksums"),
        )
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                _, output = self.run_cli(*arguments)
                self.assertIn(expected, output)
                self.assertLess(output.index(expected), output.index("+---"))

    def test_context_menu_verification_cutoffs(self):
        self.assertEqual(context_arguments("VerifyOlder3", "folder"),
                         ["verify", "folder", "--months", "3", "--verbose"])
        self.assertEqual(context_arguments("VerifyOlder", "folder"),
                         ["verify", "folder", "--months", "6", "--verbose"])

    def test_context_clean_requires_confirmation(self):
        self.assertEqual(context_arguments("Clean", "folder"), ["clean", "folder", "--verbose"])
        with patch("sys.argv", ["checksum-tree", "--context-menu", "Clean", "folder"]), \
                patch("builtins.input", side_effect=["n", ""]), \
                patch("checksum_tree.exe_entry.main") as execute:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(run(), 0)
            execute.assert_not_called()
        with patch("sys.argv", ["checksum-tree", "--context-menu", "Clean", "folder"]), \
                patch("builtins.input", side_effect=["y", ""]), \
                patch("checksum_tree.exe_entry.main", return_value=0) as execute:
            self.assertEqual(run(), 0)
            execute.assert_called_once_with(["clean", "folder", "--verbose"])

    def test_context_orphaned_lists_missing_entries(self):
        self.assertEqual(context_arguments("Orphaned", "folder"), ["orphaned", "folder", "--verbose"])

    def test_filename_round_trip(self):
        name = "zażółć, test.txt"
        self.put(name)
        self.run_cli("calculate", self.root)
        self.assertIn(name, core.read_manifest(self.root))
        content = (self.root / core.MANIFEST).read_text(encoding="utf-8")
        self.assertTrue(content.startswith('"filename","checksum","algorithm","last_calculated_at",'
                                           '"last_verification_attempt_at","last_successful_verification_at",'
                                           '"last_verification_status"'))
        self.assertIn('"zażółć, test.txt"', content)

    def test_legacy_manifest_is_rejected(self):
        file = self.put("a.txt", "abc")
        digest = core.checksum(file)
        content = f'"a.txt"  {digest}  sha256  2026-01-01T12:00:00Z  -\n'
        manifest = self.put(core.MANIFEST, content)
        self.assertEqual(self.run_cli("verify-file", file)[0], 2)
        self.assertEqual(manifest.read_text(encoding="utf-8"), content)

    def test_csv_quotes_and_empty_verification(self):
        record = core.Record("a" * 64, "sha256", "2026-01-01T12:00:00Z")
        core.write_manifest(self.root, {'a,"b".txt': record})
        self.assertEqual(core.read_manifest(self.root), {'a,"b".txt': record})

    def test_legacy_manifest_is_not_migrated(self):
        file = self.put("  spaced.txt", "abc")
        digest = core.checksum(file)
        self.put(core.MANIFEST, f"{digest}  {file.name}\n")
        manifest = self.root / core.MANIFEST
        original = manifest.read_bytes()
        self.assertEqual(self.run_cli("verify-file", file)[0], 2)
        self.assertEqual(manifest.read_bytes(), original)

    def test_invalid_legacy_row_does_not_convert(self):
        content = f'{"a" * 64}  valid.txt\nbroken\n'
        path = self.put(core.MANIFEST, content)
        self.assertEqual(self.run_cli("missing", self.root)[0], 2)
        self.assertEqual(path.read_text(encoding="utf-8"), content)

    def test_import_sha256sum_file_in_subdirectory(self):
        file = self.put("sub/file name.txt", "abc")
        digest = core.checksum(file)
        source = self.put(f"sub/{core.GPG4WIN_MANIFEST}", f"{digest.upper()}  {file.name}\n")
        self.assertEqual(self.run_cli("missing", self.root)[0], 0)
        self.assertEqual(core.read_manifest(file.parent)[file.name], core.Record(digest, "sha256", "-", "-"))
        self.assertFalse(source.exists())
        self.assertEqual(self.run_cli("verify-file", file)[0], 0)
        self.assertNotEqual(core.read_manifest(file.parent)[file.name].last_successful_verification_at, "-")

    def test_gpg4win_import_strips_windows_and_unix_paths(self):
        first = self.put("first file.txt", "abc")
        second = self.put("second.txt", "def")
        content = (
            f"{core.checksum(first)}  C:\\Archive\\first file.txt\n"
            f"{core.checksum(second)}  /old/archive/second.txt\n"
        )
        source = self.put(core.GPG4WIN_MANIFEST, content)
        self.assertEqual(self.run_cli("missing", self.root)[0], 0)
        self.assertFalse(source.exists())
        self.assertEqual(set(core.read_manifest(self.root)), {first.name, second.name})
        self.assertEqual(self.run_cli("verify", self.root)[0], 0)

    def test_gpg4win_duplicate_basenames_preserve_source(self):
        digest = "a" * 64
        source = self.put(core.GPG4WIN_MANIFEST,
                          f"{digest}  C:\\one\\file.txt\n{digest}  /two/file.txt\n")
        original = source.read_bytes()
        self.assertEqual(self.run_cli("missing", self.root)[0], 2)
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse((self.root / core.MANIFEST).exists())

    def test_existing_manifest_takes_precedence_over_sha256sum(self):
        self.put("file.txt")
        self.run_cli("calculate", self.root)
        original = (self.root / core.MANIFEST).read_bytes()
        self.put(core.GPG4WIN_MANIFEST, "invalid source")
        self.assertEqual(self.run_cli("missing", self.root)[0], 0)
        self.assertEqual((self.root / core.MANIFEST).read_bytes(), original)

    def test_invalid_sha256sum_does_not_create_manifest(self):
        source = self.put(core.GPG4WIN_MANIFEST, f'{"a" * 64}  valid.txt\nbroken\n')
        original = source.read_bytes()
        self.assertEqual(self.run_cli("missing", self.root)[0], 2)
        self.assertFalse((self.root / core.MANIFEST).exists())
        self.assertEqual(source.read_bytes(), original)

    def test_failed_migration_keeps_source(self):
        source = self.put(core.GPG4WIN_MANIFEST, f'{"a" * 64}  file.txt\n')
        with patch.object(core, "write_manifest", side_effect=OSError("write failed")):
            self.assertEqual(self.run_cli("missing", self.root)[0], 2)
        self.assertTrue(source.exists())
        self.assertFalse((self.root / core.MANIFEST).exists())


if __name__ == "__main__":
    unittest.main()
