# Runner nodes (Celery workers)

In ToothFairy4M, a **runner** is simply a Celery worker that consumes `Job`s and executes an **algorithm container** for each job.

The key properties of this architecture are:

- Runners can be **remote compute nodes**.
- No shared filesystem is required: inputs/outputs are in **MinIO object storage**.
- “Whitelisting” runner pools is done by **Celery queue routing**.

## What a runner does

At a high level:

1. The web app creates a `Job` row in MySQL.
2. A Django signal enqueues the Celery task `maxillo.tasks.process_job(job_id)`.
3. The runner downloads job inputs from MinIO into a local staging directory.
4. The runner starts the algorithm Docker image and stages `/work` into it.
5. The algorithm writes outputs under `/work/output` and an output manifest.
6. The runner uploads outputs to MinIO and updates the DB so the UI can move forward.

Implementation reference:

- The task is in `maxillo/tasks.py`.
- The runner logic is in `maxillo/runner.py`.

## Requirements for a remote runner

A machine can run jobs as long as it can reach:

- Redis (Celery broker/result backend)
- MySQL (Django metadata DB)
- MinIO (object storage)

…and it has:

- Docker installed (the runner uses the `docker` CLI)
- Access to the Docker daemon (e.g., membership in the `docker` group)

No access to the Django web container filesystem is required.

## Starting a runner

### Option A: runner via Docker Compose

The provided stack includes a `celery` service.

```bash
docker compose up -d celery
```

### Option B: runner on a remote machine (recommended for compute nodes)

On the remote machine, set environment variables (same values you would put in `.env` for the stack):

- `CELERY_BROKER_URL`
- `CELERY_RESULT_BACKEND`
- `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`
- `OBJECT_STORAGE_ENDPOINT_URL`, `OBJECT_STORAGE_ACCESS_KEY_ID`, `OBJECT_STORAGE_SECRET_ACCESS_KEY`, `OBJECT_STORAGE_BUCKET`
- `ALGORITHM_IMAGE_MAP` (or `USE_SAMPLE_ALGORITHMS=1` for dev)

Then run a worker that subscribes to the runner queues:

```bash
python -m celery -A toothfairy.celery worker -l info -Q runner
```

The worker must be able to `docker pull` / `docker run` the algorithm images you configured.

## Runner allowlisting (“whitelisting”)

A common pattern is to run multiple pools of runners, each allowed to execute only certain workloads.

ToothFairy4M implements this with **queue routing** at enqueue time:

- The enqueue logic selects a queue for the job.
- A runner machine is “allowed” to execute a job only if it subscribes to that queue.

### Configuration

By default, jobs are sent to `runner`.

You can override this with environment variables:

- `RUNNER_DEFAULT_QUEUE` (default: `runner`)
- `RUNNER_QUEUE_BY_MODALITY` (JSON dict)
- `RUNNER_QUEUE_BY_PROJECT` (JSON dict)

Example:

```env
RUNNER_DEFAULT_QUEUE=runner
RUNNER_QUEUE_BY_MODALITY={"cbct":"runner_cbct","ios":"runner_ios"}
RUNNER_QUEUE_BY_PROJECT={"maxillo":"runner_maxillo","brain":"runner_brain"}
```

Queue selection priority is:

1. Project mapping (if the job has a patient project)
2. Modality mapping
3. Default queue

### Running workers for specific queues

On a CBCT-only runner:

```bash
python -m celery -A toothfairy.celery worker -l info -Q runner_cbct
```

On a “maxillo project” runner:

```bash
python -m celery -A toothfairy.celery worker -l info -Q runner_maxillo
```

## Security notes

Queue routing is **not** a security boundary by itself.

Treat any machine that can connect to Redis/MySQL/MinIO with the provided credentials as trusted.

For production deployments:

- Put Redis/MySQL/MinIO on private networks.
- Use distinct credentials per environment.
- Prefer TLS for MinIO (`OBJECT_STORAGE_USE_SSL=1`) and avoid exposing Redis publicly.
