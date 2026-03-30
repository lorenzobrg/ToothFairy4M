# ToothFairy4M

A Django web application for managing and processing dental and medical imaging data, including Intraoral Scans (IOS) and Cone Beam Computed Tomography (CBCT).

## Main Features

- **Bite Classification**: Automatic and manual classification of dental occlusion
- **AI-Powered Captioning**: IOS and CBCT annotation using speech-to-text technology
- **CBCT Panoramic Extraction**: Automated extraction of panoramic views from CBCT scans
- **IOS Normalization**: Standardized processing of intraoral scan data
- **Multi-Modality Support**: Handle IOS, intraoral photos, teleradiography, and panoramic images
- **Data Export**: Structured export of patient data and imaging files
- **User Management**: Role-based access control and project organization

## Description

ToothFairy4M is a comprehensive platform designed for dental and maxillofacial imaging research. It provides tools for uploading, processing, annotating, and exporting medical imaging data with support for multiple modalities. The application features a modern web interface with 3D visualization capabilities and automated processing workflows.

Live instance: [https://toothfairy4m.ing.unimore.it](https://toothfairy4m.ing.unimore.it)

## Environment variables

Minimum required for the provided Docker Compose stack:

- `SECRET_KEY` (Django)
- `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD` (MySQL)

Notes:

- Django accepts either `DB_NAME/DB_USER/DB_PASSWORD` or the `MYSQL_*` variables above.
- Optional defaults exist for Redis, MinIO, and most other settings; see `.env.example`.

## Docs

- Distributed runners (remote compute nodes) and runner allowlisting: `docs/runners.md`
- Writing algorithm containers: `docs/algorithms.md`
- MinIO / object storage (including distributed MinIO deployments): `docs/minio.md`

## Running preprocessing (Celery + algorithms)

CBCT/IOS preprocessing runs asynchronously via Celery.

- Start the worker (Docker Compose): `docker compose up -d celery`
- Ensure an algorithm image is configured for the modality via `ALGORITHM_IMAGE_MAP`.

### Sample CBCT preprocessor (dev)

This repo includes a minimal CBCT algorithm container at `algorithms/cbct_sample/`.

- Build it:
	- `docker build -t toothfairy4m-cbct-sample:latest algorithms/cbct_sample`
- Enable it (choose one):
	- Set `USE_SAMPLE_ALGORITHMS=1` in `.env`, or
	- Set `ALGORITHM_IMAGE_MAP={"cbct":"toothfairy4m-cbct-sample:latest"}`

## Contact

For more information or to request an account, please contact:

**Luca Lumetti**  
Email: [luca.lumetti@unimore.it](mailto:luca.lumetti@unimore.it)
