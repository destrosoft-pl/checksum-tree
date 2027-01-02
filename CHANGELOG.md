# Changelog

## [1.1.0]

### Added

- Live progress for the current file alongside overall progress.
- Elapsed time and estimated time remaining during processing.
- Average processing speed in the summary and saved report.

### Changed

- Aligned progress bars and their indicators.
- Limited verbose console output to 100 detail rows. Full reports retain all details.

## [1.0.0]

### Added

- Recursive checksum calculation and verification with per-directory UTF-8 CSV manifests.
- Incremental and forced calculation, plus single-file calculation and verification.
- CRC32, MD5, SHA-256, BLAKE2b, SHA-512, and SHA3-512 support.
- Verification by date or age, with recorded verification outcomes.
- Gpg4win `sha256sum.txt` import and inherited exclusion rules.
- Detection and cleanup of entries for missing files.
- Interactive progress, console summaries, and saved operation reports.
- Standalone Windows executable and Explorer context-menu integration.
