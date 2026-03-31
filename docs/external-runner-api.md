# External runner API

ToothFairy4M exposes token-protected endpoints for external Celery runners.

Base path: `/api/runner/jobs/<job_id>/...`

Required headers:

- `Authorization: Bearer <token>`
- `X-Runner-Worker-Id: <worker-id>` (optional, defaults to `external-runner`)

Accepted tokens are configured in web env via `RUNNER_API_TOKENS`.

## Claim

`POST /api/runner/jobs/<job_id>/claim/`

Response examples:

- success: `{ "claimed": true, "job": { ... } }`
- conflict: `{ "claimed": false, "reason": "job_not_claimable_status_completed" }`

The returned `job` object includes:

- `id`
- `modality_slug`
- `input_file_path`
- `output_files` (existing metadata)
- `project_slug`

## Complete

`POST /api/runner/jobs/<job_id>/complete/`

Body:

```json
{
  "output_files": {
    "volume_nifti": {
      "path": "project/processed/cbct/job_1/volume.nii.gz",
      "content_type": "application/gzip"
    }
  },
  "logs": "optional stdout/stderr tail"
}
```

## Fail

`POST /api/runner/jobs/<job_id>/fail/`

Body:

```json
{
  "error": "failure message"
}
```
