# Checksum Tree Specification

The Python command-line application must meet the following requirements.

1. Recursively calculate checksums for all files in the specified directory and its subdirectories.
2. Store the information in `checksum_tree.csv`, containing entries only for files directly in that directory.
3. Use UTF-8 CSV with a header for `checksum_tree.csv`.

   ```csv
   "filename","checksum","algorithm","last_calculated_at","last_verification_attempt_at","last_successful_verification_at","last_verification_status"
   "file.txt","<checksum>","sha256","2026-01-01T12:00:00Z","-","-","-"
   ```

4. Each directory and subdirectory must have its own `checksum_tree.csv` containing all checksum information for that directory.
5. Support the legacy Gpg4win format in `sha256sum.txt`. Remove Windows and Unix directory components from imported filenames and reject duplicate resulting names.

   ```text
   <checksum>  <filename>
   ```

6. If `checksum_tree.csv` does not exist in a directory, import `sha256sum.txt` from that directory on the next read and create `checksum_tree.csv` in CSV format. Preserve the existing checksums, set the algorithm to `sha256`, and set all dates and the verification status to `-`. After a successful write, delete the source file if it has not changed during import. An existing `checksum_tree.csv` takes precedence and leaves `sha256sum.txt` unchanged. Reject unsupported CSV schemas without conversion.
7. Check for `checksum_tree_ignore.txt` in each directory and apply its exclusion patterns, such as `*.tmp`, recursively.
8. Subdirectories may have their own `checksum_tree_ignore.txt` files. Local exclusions apply to the directory and its descendants. Exclusions from parent directories are inherited.
9. Support incremental checksum calculation for files without a stored checksum.
10. Allow users to list files without checksums.
11. Allow users to recalculate checksums for all files regardless of existing entries.
12. Allow users to verify checksums for all files in the specified directory and its subdirectories.
13. Allow users to verify checksums for files whose last successful verification predates a specified date.
14. Allow users to verify checksums for files last successfully verified more than `X` months ago.
15. Treat files with a `last_successful_verification_at` value of `-` as requiring verification.
16. Allow users to recalculate one file's checksum and update its entry in `checksum_tree.csv` without affecting other entries.
17. Allow users to verify a single file's checksum.
18. Record the last verification attempt and its status (`ok`, `mismatch`, `missing_file`, or `error`). Use `-` before any attempt. Update the last successful verification date only when checksums match. Preserve the stored checksum and successful verification date on failure. Date-based selection uses the last successful verification.
19. Exclude technical files such as `checksum_tree.csv`, `sha256sum.txt`, and `checksum_tree_ignore.txt` from checksum calculation.
20. Support a choice of `crc32`, `md5`, `sha256`, `blake2b` (512 bits), `sha512`, and `sha3_512`. Default to `sha256`. Verification must use the algorithm stored in each entry.
21. Provide CLI help, the README, and application messages in English.
22. Include automated tests covering checksum calculation, verification, exclusions, and Gpg4win format migration.
23. By default, display a summary of the number of files, existing checksums, checksums requiring calculation, and successful verifications. Display filenames only in verbose mode.
24. Automatically skip files and directories with the Hidden attribute on Windows. Skip hidden directories together with their contents. Reject operations on individual hidden files.
25. Save the summary and details of each operation to a separate text file whose name includes the UTC start date and time, regardless of console verbosity. Preserve reports and exclude them from checksum calculation.
26. Allow users to identify entries whose files no longer exist and explicitly remove those entries. Preserve entries for existing excluded files and never delete data files during cleanup.
27. During verification, report the number of entries whose files no longer exist, including when a verification date cutoff is used. Preserve those entries until explicitly cleaned.
28. Include the same missing-file count during checksum calculation.
29. Before calculating or verifying directory checksums, determine the total size of files requiring work. In an interactive terminal, show overall progress with a bar, percentage, file count, and processed and total sizes. Show a second bar below it for the current file, with its percentage and processed and total sizes. Update progress while reading each file as well as when files finish.
30. Include the command, its arguments, and the target path in the summary displayed in the console and saved in the operation report.
31. Preserve completed checksum calculations and verification results when a directory operation is interrupted. Save progress periodically and when handling a user interruption.
32. Display elapsed time and the estimated time remaining for the overall task during interactive processing. Estimate remaining time from progress and elapsed processing time, and show it as unavailable until progress can be measured. Include the total elapsed task duration in the console summary and saved report.
33. Include the average processing speed in the console summary and saved report, calculated as bytes read for checksum calculation or verification divided by total elapsed task time. Display the rate in bytes per second or an appropriate binary unit per second.
34. Limit verbose console details to 100 rows. When the limit is exceeded, show the remaining row count and the path to the full report. Saved reports must retain all detail rows.
