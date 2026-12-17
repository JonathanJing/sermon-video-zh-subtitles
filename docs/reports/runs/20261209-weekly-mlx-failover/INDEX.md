# Run digest 20261209-weekly-mlx-failover

Generated 2026-12-09T23:06:35+00:00. Redacted copies only; source hashes are in manifest.json.

## verified

Source: `~/.codex/worktrees/mlx-failover/sermon-video-zh-subtitles/artifacts/mlx-failover-acceptance/verified`

- outcome `outcome.json`: **passed** exit 0 (2026-12-09T23:04:26.863537+00:00 → 2026-12-09T23:05:31.606537+00:00)
- summary `summary.json`: **passed**

Timings `timings.tsv`:

| stage | seconds |
|---|---|
| test_before_submit_really_renders_locally[before_admission] | 9.391 |
| test_before_submit_really_renders_locally[after_sync] | 9.138 |
| test_interrupted_render_reconciles_the_original_job[False-4] | 11.146 |
| test_interrupted_render_reconciles_the_original_job[True-4] | 18.587 |
| test_interrupted_return_then_real_repair | 16.394 |
