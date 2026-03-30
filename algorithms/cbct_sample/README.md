# CBCT Sample Preprocessor

This is a **minimal** CBCT preprocessing algorithm container that follows the ToothFairy4M runner contract.

It is meant as a working example so you can bring up Celery + the runner and see a CBCT job go from `pending` → `processing` → `completed`.

## What it does

- Accepts one of:
  - NIfTI input (`.nii` / `.nii.gz`)
  - DICOM series as many files (e.g. folder upload)
  - DICOM archive (`.zip`, `.tar`, `.tar.gz`, `.tgz`)
- Produces:
  - `volume.nii.gz` (`volume_nifti`)
  - `panoramic.png` (`panoramic_view`) — a simple maximum-intensity projection
  - `report.json` (`preprocess_report`) — basic metadata

## Runner contract

The runner provides:
- `TF_INPUT_MANIFEST=/work/input/manifest.json`
- `TF_OUTPUT_MANIFEST=/work/output/manifest.json`

The container must write outputs under `/work/output/` and write the output manifest JSON.

## Build

From repo root:

```bash
docker build -t toothfairy4m-cbct-sample:latest algorithms/cbct_sample
```

## Configure

Set (example):

```env
USE_SAMPLE_ALGORITHMS=1
```

Or explicitly:

```env
ALGORITHM_IMAGE_MAP={"cbct":"toothfairy4m-cbct-sample:latest"}
```
