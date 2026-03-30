import json
import os
import shutil
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import nibabel as nib
import SimpleITK as sitk
from PIL import Image


def _pick_primary_input(inputs: Dict[str, str]) -> Tuple[Optional[str], List[str]]:
    paths = [p for p in (inputs or {}).values() if p]
    if not paths:
        return None, []

    # Prefer NIfTI if present
    for p in paths:
        pl = p.lower()
        if pl.endswith(".nii.gz") or pl.endswith(".nii"):
            return p, paths
    # Otherwise return the first input
    return paths[0], paths


def _extract_archive(archive_path: str, extract_dir: str) -> None:
    lower = archive_path.lower()
    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as z:
            z.extractall(extract_dir)
        return

    # tar, tar.gz, tgz
    if lower.endswith((".tar", ".tar.gz", ".tgz")):
        mode = "r:gz" if lower.endswith((".tar.gz", ".tgz")) else "r:"
        with tarfile.open(archive_path, mode) as t:
            t.extractall(extract_dir)
        return

    raise RuntimeError(f"Unsupported archive format: {archive_path}")


def _find_dicom_root(path: str) -> str:
    # If path is already a directory, return it.
    if os.path.isdir(path):
        return path

    # If it's a file, use its parent.
    return os.path.dirname(path) or "."


def _read_dicom_series_from_dir(dicom_dir: str) -> sitk.Image:
    reader = sitk.ImageSeriesReader()
    series_ids = reader.GetGDCMSeriesIDs(dicom_dir)
    if not series_ids:
        raise RuntimeError("No DICOM series found")

    # Pick the first series ID.
    file_names = reader.GetGDCMSeriesFileNames(dicom_dir, series_ids[0])
    if not file_names:
        raise RuntimeError("No DICOM files found for series")

    reader.SetFileNames(file_names)
    return reader.Execute()


def _make_panoramic_png_from_volume(volume_path: str, out_png: str) -> Dict[str, int]:
    # Load as float32 for percentile scaling.
    img = nib.load(volume_path)
    data = img.get_fdata(dtype=np.float32)

    # Heuristic downsample to avoid huge RAM usage in sample.
    # (CBCT is typically big; this is intentionally simple.)
    if data.ndim == 3:
        z, y, x = data.shape
        step = 1
        if z > 600:
            step = 2
        if z > 1200:
            step = 3
        if step > 1:
            data = data[::step, :, :]

        mip = np.max(data, axis=0)
    else:
        mip = np.squeeze(data)

    # Percentile windowing
    p1, p99 = np.percentile(mip, (1.0, 99.0))
    denom = (p99 - p1) if (p99 - p1) > 1e-6 else 1.0
    mip_n = np.clip((mip - p1) / denom, 0.0, 1.0)
    mip_u8 = (mip_n * 255.0).astype(np.uint8)

    Image.fromarray(mip_u8).save(out_png)
    return {"width": int(mip_u8.shape[1]), "height": int(mip_u8.shape[0])}


def main() -> int:
    input_manifest_path = os.environ.get("TF_INPUT_MANIFEST")
    output_manifest_path = os.environ.get("TF_OUTPUT_MANIFEST")

    if not input_manifest_path:
        raise SystemExit("TF_INPUT_MANIFEST is required")
    if not output_manifest_path:
        raise SystemExit("TF_OUTPUT_MANIFEST is required")

    with open(input_manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    job = manifest.get("job") or {}
    job_id = job.get("id")

    inputs = manifest.get("inputs") or {}
    primary, all_paths = _pick_primary_input(inputs)
    if not primary:
        raise SystemExit("No inputs provided")

    output_manifest_file = Path(output_manifest_path)
    output_dir = output_manifest_file.parent
    output_dir.mkdir(parents=True, exist_ok=True)

    out_volume = str(output_dir / "volume.nii.gz")
    out_pano = str(output_dir / "panoramic.png")
    out_report = str(output_dir / "report.json")

    source_kind = "unknown"
    tmp_root = tempfile.mkdtemp(prefix=f"tf_cbct_sample_{job_id}_")
    try:
        primary_lower = primary.lower()

        if primary_lower.endswith((".nii.gz", ".nii")):
            source_kind = "nifti"
            img = nib.load(primary)
            nib.save(img, out_volume)

        elif primary_lower.endswith((".zip", ".tar", ".tar.gz", ".tgz")):
            source_kind = "dicom_archive"
            extract_dir = os.path.join(tmp_root, "extract")
            os.makedirs(extract_dir, exist_ok=True)
            _extract_archive(primary, extract_dir)
            dicom_dir = extract_dir
            image = _read_dicom_series_from_dir(dicom_dir)
            sitk.WriteImage(image, out_volume, True)

        else:
            # Treat multi-file inputs as a DICOM folder upload (e.g., many .dcm files)
            if len(all_paths) <= 1:
                raise SystemExit(
                    "Unsupported CBCT input. Provide NIfTI (.nii/.nii.gz) or a DICOM archive (.zip/.tar/.tar.gz/.tgz) or a folder upload."
                )

            source_kind = "dicom_folder"
            dicom_dir = os.path.join(tmp_root, "dicom")
            os.makedirs(dicom_dir, exist_ok=True)

            for idx, p in enumerate(all_paths):
                # Keep original basename if possible; fall back to numbered names.
                base = os.path.basename(p) or f"slice_{idx}.dcm"
                dest = os.path.join(dicom_dir, base)
                # Avoid accidental overwrite.
                if os.path.exists(dest):
                    dest = os.path.join(dicom_dir, f"{idx}_{base}")
                shutil.copyfile(p, dest)

            image = _read_dicom_series_from_dir(dicom_dir)
            sitk.WriteImage(image, out_volume, True)

        pano_meta = _make_panoramic_png_from_volume(out_volume, out_pano)

        report = {
            "version": 1,
            "job_id": job_id,
            "source_kind": source_kind,
            "input_count": len(all_paths),
            "primary_input": os.path.basename(primary),
            "outputs": {
                "volume_nifti": os.path.basename(out_volume),
                "panoramic_view": os.path.basename(out_pano),
                "preprocess_report": os.path.basename(out_report),
            },
            "panoramic": pano_meta,
        }
        with open(out_report, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

        out_manifest = {
            "outputs": {
                "volume_nifti": {"path": os.path.basename(out_volume), "content_type": "application/octet-stream"},
                "panoramic_view": {"path": os.path.basename(out_pano), "content_type": "image/png"},
                "preprocess_report": {"path": os.path.basename(out_report), "content_type": "application/json"},
            }
        }
        output_manifest_file.write_text(json.dumps(out_manifest, indent=2) + "\n", encoding="utf-8")
        print(f"CBCT sample preprocessing complete (job_id={job_id}, source={source_kind})")
        return 0
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
