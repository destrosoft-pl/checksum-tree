# Checksum Tree Development

## Project guidance

- Read `SPECIFICATION.md` for functional requirements and `README.md` for usage.
- Keep CLI help, application messages, README, specification, and code comments in English.
- Keep implementation details and CLI syntax in the README. Keep the specification focused on functional requirements.
- Do not add migrations between CSV schemas unless explicitly requested. Preserve the existing Gpg4win `sha256sum.txt` import behavior.
- Preserve checksum reference values and the last successful verification date when verification fails.
- Keep generated reports and other technical files excluded from checksum processing.

## Validation

- Add or update automated tests for behavioral changes.
- Run `python -m unittest discover -s tests -v` after code changes. Use `.build-venv\Scripts\python.exe` on Windows if the default Python is unavailable.
- After code changes, rebuild the Windows executable with `scripts\windows\build-exe.ps1`. Use `-SkipInstall` when the build environment is already prepared.
- If Windows locks the existing executable, build to a separate output directory and report the location. Do not terminate user processes to unlock it.
- Documentation-only changes do not require an executable rebuild.
