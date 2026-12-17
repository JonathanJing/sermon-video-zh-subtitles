# Run digest 20261209-weekly-production-efficiency

Generated 2026-12-10T01:01:16+00:00. Redacted copies only; source hashes are in manifest.json.

## mlx-sync

Source: `~/.codex/worktrees/weekly-production-efficiency-20261209/sermon-video-zh-subtitles/artifacts/weekly-efficiency-evidence/mlx-sync`

- outcome `outcome.json`: **pass** exit ? (? → ?)

Timings `timings.tsv`:

| case | mode | resumeWallSeconds | ttsStageWallSeconds | resumeThroughRenderWallSeconds | rendered | skipped | unchangedRawShaMatches | editedRawShaDifferences | audioFinishAndDecodeWallSeconds | resumeThroughAudioWallSecondsExcludingBenchmarkChecks |
|---|---|---|---|---|---|---|---|---|---|---|
| a1 | baseline | 0.118 | 26.533 | 26.651 | 16 | 0 | 11 | 5 | 0.703 | 27.354 |
| b1 | selective | 0.146 | 11.168 | 11.314 | 5 | 11 | 11 | 5 | 0.685 | 11.999 |
| b2 | selective | 0.139 | 10.964 | 11.103 | 5 | 11 | 11 | 5 | 0.711 | 11.814 |
| a2 | baseline | 0.116 | 26.511 | 26.628 | 16 | 0 | 11 | 5 | 0.714 | 27.342 |

## hosting-stage2

Source: `~/.codex/worktrees/weekly-production-efficiency-20261209/sermon-video-zh-subtitles/artifacts/weekly-efficiency-evidence/hosting-stage2`

- outcome `outcome.json`: **pass** exit ? (? → ?)
- summary `summary.json`: **pass**

Timings `timings.tsv`:

| trial | implementation | seconds | cloneCalls | sealScans | validationScans | fullShaBytes |
|---|---|---|---|---|---|---|
| 1 | before | 0.940275 | 2 | 2 | 2 | 1610661970 |
| 1 | after | 0.463797 | 1 | 1 | 1 | 805331772 |
| 2 | after | 0.468258 | 1 | 1 | 1 | 805331772 |
| 2 | before | 0.948619 | 2 | 2 | 2 | 1610661970 |
| 3 | before | 0.962932 | 2 | 2 | 2 | 1610661970 |
| 3 | after | 0.478042 | 1 | 1 | 1 | 805331772 |
| 4 | after | 0.471073 | 1 | 1 | 1 | 805331772 |
| 4 | before | 0.953448 | 2 | 2 | 2 | 1610661970 |
| 5 | before | 0.950427 | 2 | 2 | 2 | 1610661970 |
| 5 | after | 0.693997 | 1 | 1 | 1 | 805331772 |

## regression

Source: `~/.codex/worktrees/weekly-production-efficiency-20261209/sermon-video-zh-subtitles/artifacts/weekly-efficiency-evidence/regression`

- outcome `outcome.json`: **pass** exit ? (? → ?)
