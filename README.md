# Checksum Tree

A Python command-line application for calculating and verifying checksums in a directory tree. Requires Python 3.10 or later. No additional libraries are needed at runtime.

## Why Checksum Tree?

Checksum Tree is designed for **long-term file management and integrity monitoring** of local archives, backups, and large file collections. It keeps a checksum manifest in each directory and records when each file was last successfully verified, so you can track the state of a collection and plan recurring integrity checks over months or years.

- **Selective verification** checks files whose last successful verification is older than a chosen date or number of months.
- **Long-term oversight** keeps verification dates and outcomes alongside each file's checksum, helping you identify files that need another check and review the latest result.
- **Preserved reference checksums** help reveal unexpected changes. A failed verification records the outcome while keeping the original checksum and last successful verification date.
- **Incremental processing** calculates missing checksums and saves completed results periodically. After Ctrl+C, rerunning `calculate` can continue with the remaining files.
- **Portable manifests** use UTF-8 CSV files stored alongside the files they describe. Each entry records its own algorithm and verification metadata.
- **Practical archive management** identifies files without checksums and entries for deleted files, supports inherited exclusion rules, and lets you clean up missing-file entries explicitly.
- **Windows integration** includes a standalone executable and Explorer context-menu actions for common tasks.
- **Visible progress and reporting** show processed and total sizes in an interactive terminal and save detailed reports for later review.

Checksum Tree supports CRC32, MD5, SHA-256, BLAKE2b, SHA-512, and SHA3-512. SHA-256 is the default for new calculations.

## Usage

From the project directory:

```powershell
python -m checksum_tree calculate "D:/Data"
python -m checksum_tree missing "D:/Data"
python -m checksum_tree missing "D:/Data" --verbose
python -m checksum_tree calculate "D:/Data" --force
python -m checksum_tree calculate "D:/Data" --force --algorithm sha512
python -m checksum_tree verify "D:/Data"
python -m checksum_tree verify "D:/Data" --before 2026-01-01
python -m checksum_tree verify "D:/Data" --months 6
python -m checksum_tree calculate-file "D:/Data/file.bin"
python -m checksum_tree calculate-file "D:/Data/file.bin" --algorithm blake2b
python -m checksum_tree verify-file "D:/Data/file.bin"
```

Optionally install the command in your active environment with `python -m pip install -e .`. You can then use `checksum-tree` in place of `python -m checksum_tree`.

## Commands

| Command | Behavior |
| --- | --- |
| `calculate DIRECTORY` | Calculates checksums for files without an entry. Sets `last_calculated_at` for new entries and leaves existing entries unchanged. |
| `calculate DIRECTORY --force` | Recalculates all included files, updates `last_calculated_at`, and resets verification dates and status to `-`. |
| `calculate DIRECTORY --algorithm NAME` | Uses the selected algorithm for missing checksums. Combine with `--force` to replace existing checksums. |
| `missing DIRECTORY` | Reports the number of files without a manifest entry. Add `--verbose` to list them. |
| `orphaned DIRECTORY` | Finds manifest entries whose files no longer exist. Add `--verbose` to see their paths. |
| `clean DIRECTORY` | Removes entries for files that no longer exist. Add `--verbose` to see removed paths. |
| `verify DIRECTORY` | Compares stored checksums and updates the verification attempt date and status. Updates the last successful verification date only on a match. |
| `verify DIRECTORY --before DATE` | Verifies entries last verified before the ISO date, including never-verified entries. |
| `verify DIRECTORY --months N` | Verifies entries last verified more than N calendar months ago, including never-verified entries. |
| `calculate-file FILE [--algorithm NAME]` | Recalculates one file's checksum, updates `last_calculated_at`, and resets its verification metadata. Other entries are preserved. |
| `verify-file FILE` | Verifies one file and updates its verification attempt date and status. Updates the last successful verification date only on a match. |

`--before` and `--months` are mutually exclusive. A date without a time means midnight UTC. A timezone-aware ISO timestamp such as `2026-01-01T12:00:00Z` is also accepted. Entries exactly at the cutoff are skipped. During verification, a missing checksum is reported as `missing` and is not calculated automatically.

Calculation and verification also count manifest entries whose files no longer exist. These appear as `missing-file` in details. During verification they cause exit code 1, even when a verification date cutoff is used. Use `clean` to remove those entries explicitly.

Exit code 0 indicates success, 1 indicates a missing checksum, mismatch, or file processing error, and 2 indicates invalid arguments or an error that prevents the operation.

Commands print a summary by default. It includes the number of files, existing checksums at the start, checksums needed and calculated, successful verifications, mismatches, and errors. Use `--verbose` or `-v` before or after the command to show file paths and detailed results.

The summary displays the active work mode above the table, including the selected calculation algorithm or verification cutoff where applicable. It also shows the command with its arguments and the target path. The command is reconstructed for PowerShell on Windows and for a POSIX shell on other platforms. In verbose mode, file-level details appear after the summary in a table with status, file path, size in bytes, and message columns.

Every run also writes the summary and available file-level details to a UTF-8 text file in the selected directory, or the file's parent directory for single-file commands. The filename includes the UTC start time, for example `checksum_tree_output_20260101_120000_123456Z.txt`. Existing reports are preserved; a numeric suffix is added if the name already exists. Reports contain no ANSI colors and are excluded from checksums. The `--verbose` option controls console details only.

The console shows at most 100 detail rows. If more are available, it reports the remaining count and the path to the full report. The saved report always contains all detail rows.

During calculation and verification, an interactive terminal shows total progress and a second bar for the current file. Both update as chunks are read, including for large individual files. The display includes processed and total sizes, file counts, elapsed time, and an estimated time remaining when enough progress has been made. ETA uses the average processing rate and may change as file speeds vary. The summary and saved report include the total elapsed task time and average processing speed. The speed is the number of bytes read for checksums divided by total task time, including directory scanning and other processing overhead. The display adapts to terminal width. Redirected output does not include progress bars.

Completed results are saved to each directory's `checksum_tree.csv` after 10 seconds or 10,000 changed entries, whichever comes first, and when you interrupt with Ctrl+C. The interval is checked between files. Run `calculate DIRECTORY` again to calculate only missing checksums. A forced recalculation with `--force` starts over when rerun. Verification results are also saved, and date-based verification can skip files already successfully verified within the selected period. An abrupt termination can lose changes since the last checkpoint or the file currently being read.

Summary lines use ANSI colors in supported terminals. Colors are disabled when output is redirected, when the terminal is marked as dumb, or when the `NO_COLOR` environment variable is set.

## Algorithms

The default for calculations is `sha256`. Use `--algorithm` or `-a` with `calculate` and `calculate-file` to select one of the following.

| Name | Output | Intended use |
| --- | --- | --- |
| `crc32` | 32 bits | Fast detection of accidental corruption |
| `md5` | 128 bits | Compatibility with older tools |
| `sha256` | 256 bits | General-purpose default |
| `blake2b` | 512 bits | Cryptographic hashing with good performance |
| `sha512` | 512 bits | Higher collision resistance |
| `sha3_512` | 512 bits | Alternative cryptographic construction |

CRC32 and MD5 are unsuitable for protection against deliberate manipulation. Verification always uses the algorithm stored for each file, so a manifest may contain multiple algorithms.

## Manifests

Each processed directory has one `checksum_tree.csv` containing entries for files directly in that directory. It uses UTF-8 CSV with a header. An example is

```csv
"filename","checksum","algorithm","last_calculated_at","last_verification_attempt_at","last_successful_verification_at","last_verification_status"
"file.txt","ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad","sha256","2026-01-01T12:00:00Z","-","-","-"
```

All fields, including headers, are written in double quotes. The algorithm is recorded per file. Dates use UTC, and `-` indicates an unknown date. `last_verification_attempt_at` records the latest attempt, while `last_successful_verification_at` changes only after a match. Date-based verification uses the last successful verification.

The following table summarizes how commands update the date fields in an entry.

| Operation | `last_calculated_at` | `last_verification_attempt_at` | `last_successful_verification_at` |
| --- | --- | --- | --- |
| Calculate a new checksum | Current UTC time | `-` | `-` |
| Recalculate a checksum | Current UTC time | `-` | `-` |
| Verify: match | Unchanged | Current UTC time | Current UTC time |
| Verify: mismatch, missing file, or error | Unchanged | Current UTC time | Unchanged |
| Skip verification due to the date cutoff | Unchanged | Unchanged | Unchanged |

Verification updates apply to existing entries. A file without a checksum has no entry to update. Listing files and removing orphaned entries do not update the dates of retained entries.

`last_verification_status` records the latest outcome: `ok`, `mismatch`, `missing_file`, `error`, or `-` for no attempt. A mismatch or error preserves the stored checksum and last successful verification date. Recalculating a checksum resets verification metadata.

The legacy Gpg4win-compatible `<checksum>  <filename>` format remains supported. If `checksum_tree.csv` does not exist, the application imports `sha256sum.txt` from the same directory on the next read, including by `missing`. After successfully writing `checksum_tree.csv`, it deletes the unchanged source file. An existing `checksum_tree.csv` takes precedence and leaves `sha256sum.txt` untouched.

The Gpg4win import sets the algorithm to `sha256` and all dates and the status to `-`. Windows and Unix directory components are removed from filenames, so entries refer to files directly in the source directory. Duplicate resulting filenames cause the import to fail without deleting the source. All rows are validated before import.

The `calculate` command preserves entries for deleted or excluded files. Use `orphaned` to review absent files and `clean` to remove their entries. Existing excluded or hidden files are retained. Cleanup does not delete data files. An invalid manifest causes an error and is left unchanged. Manifests are written through a temporary file and an atomic replacement.

## Exclusions

Create a UTF-8 file named `checksum_tree_ignore.txt` in any directory, for example

```text
# Temporary files and directories
*.tmp
cache/
build/output.bin
```

Each nonempty line is a glob pattern using Python's `fnmatch` syntax. Lines beginning with `#` are comments. A pattern without a slash matches a name at any depth. A pattern with a slash matches the path relative to the directory containing the rule. A trailing slash restricts the match to directories. Matching is case-sensitive. In `fnmatch` syntax, `*` can also match a slash.

Rules are inherited by subdirectories. Local rules apply only to their own directory and its descendants. When processing starts at a given directory, inheritance starts there. Excluded directories are not visited. `checksum_tree.csv`, `sha256sum.txt`, rule files, and symbolic links are always skipped. Single-file commands operate directly on the specified file and do not apply pattern-based exclusion rules.

On Windows, files and directories with the Hidden attribute are automatically excluded. Hidden directories are skipped with their contents. Single-file commands also reject hidden files.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Windows executable

The Windows build is a standalone console executable. Python is not required on the computer that runs it. Build on Windows for the target architecture.

From the project directory:

```powershell
.\scripts\windows\build-exe.ps1
```

The script creates a local build environment, installs PyInstaller from `requirements-build.txt`, and writes the release files to `dist`. Building requires Python 3.10 or later and access to the Python package index. To rebuild with the existing build environment without installing dependencies, use `-SkipInstall`.

The executable uses the icon in `assets/checksum-tree.ico`. To regenerate it on Windows, run `.\scripts\windows\create-icon.ps1` before building.

Run the executable directly:

```powershell
.\dist\checksum-tree.exe calculate D:\Data
.\dist\checksum-tree.exe verify D:\Data --months 6 --verbose
```

Copy `dist\checksum-tree.exe` to another Windows computer to use the CLI there. The build is unsigned and Windows may show a security warning.

## Windows Explorer context menu

Copy the contents of `dist` to a permanent folder on the target computer. From that folder, install the menu for the current Windows user.

The `menu-icons` folder contains the icons used by individual menu actions. Keep it alongside the installer and executable after installation. To regenerate the source icons on Windows, run `.\scripts\windows\create-menu-icons.ps1` from the project directory.

```powershell
.\install-context-menu.ps1
```

Right-click a folder, a folder background, or a file and select **Checksum Tree**. Windows 11 may show it under **Show more options**. The executable displays the summary and details, then waits for Enter before closing. No Python installation or PowerShell launcher is needed at runtime.

Folder actions include verification of files last checked more than 3 or 6 months ago.
The **Clean missing file entries** action asks for confirmation before removing entries from the manifest. It never deletes data files.
The **Find missing file entries** action lists entries whose files no longer exist without removing them.

Keep the executable at its installed location. Re-run the installer if you move it. When installing from the source tree, run `.\scripts\windows\install-context-menu.ps1` after building, or pass the executable path with `-Executable`.

To remove the menu:

```powershell
.\uninstall-context-menu.ps1
```

The scripts require permission to run under your PowerShell execution policy. Recalculating existing checksums asks for confirmation because it replaces the stored values.

## License

Checksum Tree is licensed under the [MIT License](LICENSE).
