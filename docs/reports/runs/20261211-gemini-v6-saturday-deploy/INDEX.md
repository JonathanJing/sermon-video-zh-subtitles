# Run digest 20261211-gemini-v6-saturday-deploy

Generated 2026-12-12T01:01:09+00:00. Redacted copies only; source hashes are in manifest.json.

## report

Source: `~/SynologyDrive/GitHub/Active/sermon-video-zh-subtitles/artifacts/gemini-v6-deploy-20261212/report`

- outcome `outcome.json`: **code_deployed_google_opt_in_pending** exit 1 (2026-12-12T00:18:43Z → 2026-12-12T00:32:45Z)
- summary `summary.json`: **code_deployed_google_opt_in_pending**

Timings `timings.tsv`:

| stage | status | elapsedSeconds |
|---|---|---|
| frozen_subset | passed | 7.11 |
| weekly_regression | failed | 102.26 |
| baseline_diagnostic | failed | 1.52 |
| controlled_same_week | passed | 0.51 |
| local_replay_2026-10-25 | passed | 2.41 |
| local_replay_2026-11-01 | passed | 2.18 |
| cloud_sync_interval | passed | 16.81 |

Failed stages: `frozen_subset`, `weekly_regression`, `baseline_diagnostic`, `controlled_same_week`, `local_replay_2026-10-25`, `local_replay_2026-11-01`, `cloud_sync_interval`

## activation

Source: `~/SynologyDrive/GitHub/Active/sermon-video-zh-subtitles/artifacts/gemini-v6-deploy-20261212/activation`

- outcome `outcome.json`: **enabled_saturday_only_awaiting_source** exit 0 (2026-12-12T00:43:57+00:00 → 2026-12-12T00:44:15+00:00)
- summary `summary.json`: **enabled_saturday_only_awaiting_source**

Timings `timings.tsv`:

| stage | status | elapsedSeconds |
|---|---|---|
| activation_to_service_readback | passed | 18 |

Failed stages: `activation_to_service_readback`

## entrypoints

Source: `~/SynologyDrive/GitHub/Active/sermon-video-zh-subtitles/artifacts/gemini-v6-deploy-20261212/entrypoints`

- outcome `outcome.json`: **entrypoints_deployed_legacy_failure_reproduced** exit 1 (2026-12-12T00:47:14Z → 2026-12-12T01:00:01+00:00)
- summary `summary.json`: **entrypoints_deployed_legacy_failure_reproduced**

Timings `timings.tsv`:

| stage | status | elapsedSeconds |
|---|---|---|
| integration | passed | 205.93 |
| deployment | failed | 113.42 |
| feature-final | passed | 13.18 |
| pin-final | passed | 12.76 |
| source-handoff | passed | 14.7 |
| pin-handoff | passed | 14.23 |
| cloud_sync_interval | passed | 16.34 |

Failed stages: `integration`, `deployment`, `feature-final`, `pin-final`, `source-handoff`, `pin-handoff`, `cloud_sync_interval`
