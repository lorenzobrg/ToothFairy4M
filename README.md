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

Minimum required for the web stack:

- `SECRET_KEY` (Django)
- `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD` (MySQL)
- `RUNNER_API_TOKENS` (token(s) accepted by runner callback API)

Notes:

- Django accepts either `DB_NAME/DB_USER/DB_PASSWORD` or the `MYSQL_*` variables above.
- Optional defaults exist for Redis, MinIO, and most other settings; see `.env.example`.
- Recommended environment files:
  - `.env.dev.example` for development web stack
  - `.env.prod.example` for production web stack
  - `.env.runner.example` for external cookiecutter runner workers

## Docs

- Distributed runners (remote compute nodes) and runner allowlisting: `docs/runners.md`
- Writing algorithm containers: `docs/algorithms.md`
- MinIO / object storage (including distributed MinIO deployments): `docs/minio.md`

## Running web stack in dev/prod mode

Development:

```bash
cp .env.dev.example .env.dev
docker compose -f docker-compose.yml -f docker-compose.dev.yml --env-file .env.dev up -d
```

Production:

```bash
cp .env.prod.example .env.prod
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod up -d
```

Both modes use distinct container names (`*-dev` vs `*-prod`) and can be isolated by queue and broker configuration.

## Running preprocessing (external Celery runners + algorithms)

CBCT/IOS preprocessing runs asynchronously via **external** Celery workers generated with `toothfairy4m-runner`.

- Web enqueues task `RUNNER_TASK_NAME` (default `toothfairy4m_runner.process_job`).
- External worker claims/completes/fails jobs via token-protected Runner API.
- External worker downloads RAW artifacts and uploads processed artifacts in MinIO.
- Algorithm container only works on `/work/input` and `/work/output`.

Runner startup example:

```bash
cp .env.runner.example .env.runner
docker compose -f docker-compose.yml -f docker-compose.dev.yml -f docker-compose.runners.demo.yml --env-file .env.dev up -d redis minio
docker compose -f docker-compose.yml -f docker-compose.dev.yml -f docker-compose.runners.demo.yml --env-file .env.runner up -d runner_ios
```

## Contact

For more information or to request an account, please contact:

**Luca Lumetti**  
Email: [luca.lumetti@unimore.it](mailto:luca.lumetti@unimore.it)
