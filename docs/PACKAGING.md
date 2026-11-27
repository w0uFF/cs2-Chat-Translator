# Packaging and validation

The current Go installer is an unsigned side-by-side development installer for users with an existing V18 Python 3.11 x64 environment and language models. It checks the installed direct dependencies, creates a separate V19-test directory and uses settings-v19.json. It does not install a new runtime or create shortcuts. A full graphical installer and updater are planned but not implemented.

The Windows CI workflow uses GitHub-hosted runners only, read-only repository permissions, and no repository secrets. Tests use mocked foreground/translation adapters. Its build artifact is for testing, not an automatically published release.

Known direct requirements: Argos Translate 1.11.0 and langdetect 1.0.9. Model provenance, redistribution rights, notices, and all resolved transitive dependencies still require a complete review. No model or dependency binaries are bundled in the installer.

Native Windows game behavior, real inference quality, and live delivery require separate verification. Live delivery remains disabled.
