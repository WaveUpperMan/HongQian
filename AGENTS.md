# Project guidance

- On a new chat or handoff, read HANDOFF.md first, then verify current Git state
  and linked evidence before continuing. It describes the latest milestone and
  proposed next work; it is not a substitute for current user instructions.
- Read README.md, docs/support-matrix.md and docs/ir-contract.md before changes.
- The input boundary is APK-only. Fixture sources may be test oracles but must
  never be read by the converter or used as package-name-specific templates.
- Unknown behavior must block conversion; do not silently replace it with TODOs.
- Distinguish project generation, HarmonyOS compilation, signing, installation,
  host semantic checks and real device comparison in all reports.
- Preserve source APK hashes, actual tool versions, original error logs and AI
  contribution records. Do not claim independent/blind apps for fixture variants.
- Run `.venv/Scripts/python.exe -m pytest -q` after relevant code changes. Rebuild
  fixtures with scripts/build_android_fixtures.py if fixture sources change.
- `scripts/verify_host_semantics.py` is an independent HOST-ONLY comparison,
  not evidence of Android or HarmonyOS device execution.
- Keep tool downloads and caches on D:; C: has very limited free space.
- Use the user's developer account for eventual signing; generated public code
  must contain no private key, password or device-bound certificate material.
- Source PDFs in the parent folder remain the competition rule references.
- User requires complete project traceability: keep dated work logs in records/,
  retain original failed runs, command/exit logs, tool versions, source/APK/HAP
  hashes and AI-use records. Use fresh directories for corrected reruns.
- Provide a reviewable evidence index and local integrity-checked source/evidence
  package for milestones. Never include private signing material or SDK caches;
  never describe a local package as an actual competition upload.
