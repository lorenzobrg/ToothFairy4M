# MinIO / object storage

ToothFairy4M stores all artifacts (uploads, intermediate files, processed outputs) in **MinIO object storage**.

The application and runner treat paths as **object keys** (strings) rather than filesystem paths.

## Configuration

Relevant environment variables:

- `OBJECT_STORAGE_ENDPOINT_URL` (e.g. `http://minio:9000`)
- `OBJECT_STORAGE_ACCESS_KEY_ID`
- `OBJECT_STORAGE_SECRET_ACCESS_KEY`
- `OBJECT_STORAGE_BUCKET` (default: `toothfairy4m`)

The bucket is created lazily on first use.

## Key layout

The code generally uses a convention like:

- `{project}/raw/{modality}/...` for uploaded inputs
- `{project}/processed/{modality}/job_{id}/...` for algorithm outputs

This is a convention, not a hard requirement; the DB stores the actual keys.

## Distributed MinIO (multi-node storage)

MinIO can be deployed in a **distributed** configuration across multiple servers and drives.

Operationally this means:

- You run a MinIO cluster (multiple nodes) with erasure-coded storage.
- You expose a single endpoint (often through a load balancer).
- ToothFairy4M continues to use a single `OBJECT_STORAGE_ENDPOINT_URL`.

From the application’s perspective there is **no code change** required: as long as the endpoint speaks the S3-compatible API, the runner and web app work the same way.

## Notes for production

- Prefer TLS termination for MinIO (`OBJECT_STORAGE_USE_SSL=1`).
- Keep MinIO, MySQL, and Redis on private networks.
- Treat MinIO credentials as secrets; don’t reuse between environments.
