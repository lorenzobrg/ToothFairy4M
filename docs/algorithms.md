# Writing algorithms (one container per algorithm)

In ToothFairy4M, an **algorithm** is a Docker image that reads inputs under `/work/input` and writes outputs under `/work/output`.

The runner (Celery worker) is responsible for:

- Downloading inputs from MinIO into a staging directory
- Copying that staging directory into the container as `/work`
- Running the container
- Uploading produced outputs back to MinIO

A reference implementation is generated via `toothfairy4m-runner` cookiecutter.

The recommended template is the cookiecutter runner repo (`toothfairy4m-runner/`), which scaffolds:

- algorithm `entrypoint.py`
- external Celery runner (`runner/`) that handles MinIO + Docker + job callbacks

## Configure which image runs

The mapping from modality → Docker image is configured in the **external runner** via `ALGORITHM_IMAGE_MAP`.

Example:

```env
ALGORITHM_IMAGE_MAP={"cbct":"ghcr.io/acme/cbct:1.2.3","ios":"ghcr.io/acme/ios:4.5.6"}
```

This map is no longer required by the ToothFairy4M web container.

## Filesystem contract

Inside the algorithm container:

- Inputs are available under `/work/input/`
- The algorithm must write outputs under `/work/output/`
- The algorithm must write `/work/output/manifest.json`

The runner sets these environment variables:

- `TF_JOB_ID`
- `TF_MODALITY`
- `TF_INPUT_MANIFEST=/work/input/manifest.json`
- `TF_OUTPUT_MANIFEST=/work/output/manifest.json`

Important: algorithm containers should not call ToothFairy4M APIs and should not handle object storage credentials directly by default.
All artifact download/upload is done by the external runner.

## Input manifest format

The runner writes `/work/input/manifest.json`.

Current structure (version 1):

```json
{
  "version": 1,
  "job": {"id": 123, "modality": "cbct"},
  "inputs": {
    "input": "/work/input/input__scan.nii.gz",
    "file_0": "/work/input/file_0__IM0001.dcm"
  },
  "source_keys": [
    "maxillo/raw/cbct/patient_42/scan.nii.gz"
  ]
}
```

Notes:

- `inputs` is a mapping of logical name → *container path*.
- `source_keys` lists the original object-storage keys (useful for provenance).

## Output manifest format

The algorithm must write `/work/output/manifest.json` containing at least an `outputs` object.

Example:

```json
{
  "version": 1,
  "outputs": {
    "volume_nifti": {"path": "volume.nii.gz", "content_type": "application/gzip"},
    "panoramic_view": {"path": "panoramic.png", "content_type": "image/png"},
    "preprocess_report": {"path": "report.json", "content_type": "application/json"}
  }
}
```

Rules:

- Each output value can be either:
  - a string path, or
  - an object `{ "path": ..., "content_type": ... }`
- Paths may be relative to `/work/output` (recommended) or absolute.
- The runner uploads each declared output to MinIO and writes the resulting object keys into `Job.output_files`.

## Best practices

- Be deterministic: fixed output filenames make downstream handling easier.
- Log to stdout/stderr; the runner captures and stores logs on failure paths.
- Validate inputs early and fail with a clear error message.
- Don’t assume a shared filesystem or GPU unless your target runner pool provides it.

## Testing an algorithm locally

You can simulate what the runner does by creating a directory with this structure:

```
work/
  input/
    manifest.json
    ...input files...
  output/
```

Then run your image with `/work` staged in (bind mount is fine when testing locally):

```bash
docker run --rm -v "$PWD/work:/work" your-image:tag
```

When using the real runner, the staging uses `docker cp` (not bind mounts), so your algorithm should not rely on special mount options.
