# AI Factory Workload Lifecycle Manager

A workload lifecycle manager that takes GPU training and inference workloads on Kubernetes from development to serving.
In the development phase it manages Kubeflow Notebooks through **request → reconcile → GitLab repository · PVC · Notebook CR → running IDE**.
A versioned pipeline template then runs as one staged job, **image build (Jenkins → Harbor) → training (Kubeflow Pipelines) → serving (KServe)**,
driven by a Celery chain that polls each stage and records the result in the run status.

| Component | Code |
|---|---|
| Pipeline Template Manager | `pipeline/template/service.py` (validate each stage → create Jenkins job · register KFP pipeline version · store KServe spec → version the template) |
| Pipeline Run Orchestrator | `pipeline/run/service.py` (validate · create PENDING stage runs), `pipeline/run/tasks.py` (Celery chain of run · poll tasks, success/failure callbacks) |
| DevOps Stage (build) | `jenkins/template/` (`config.xml.j2` · `pipeline.groovy.j2` rendering: GitLab checkout → Kaniko build → Harbor push), `jenkins/run/` (queue → build tracking), `jenkins/client.py` |
| MLOps KFP Stage (training) | `kubeflow/template/` (component · pipeline DSL rendering → compile → register), `kubeflow/run/` (run · state sync), `kfp_client.py`, `mlmd_client.py` (component artifacts) |
| MLOps Serving Stage | `kserve/template/`, `kserve/run/` (model URI from the KFP output artifact → InferenceService create/patch → Ready check), `kserve/client.py` |
| Notebook API | `notebook/notebook/` (spec · validation · start/stop/delete requests), `notebook/image/` (image catalog), `notebook/volume/` (PVC reuse · retain/delete policy) |
| Notebook Reconciler | `notebook/reconcile/` (background thread: desired state → one Kubernetes step per cycle → observed state) |
| Notebook Kubernetes adapter | `notebook/k8s/` (Notebook CR manifest with git clone init container, Pods, CR access) |
| Notebook GitLab integration | `notebook/gitlab/` (project provisioning · branch protection · project access token → Git Secret · cleanup), `gitlab/client.py` |
| HTTP API | `endpoint/` (pipeline template · pipeline run · stage detail · serving · notebook routers) |
| Core | `core/config.py` (settings), `core/db/` (SQLAlchemy session · transactions), `core/celery.py` (Celery app), `core/fastapi/` (middleware) |

## Layout

| Directory | Description |
|---|---|
| `app/` | Source code (FastAPI app in `app/__init__.py`, entry point `main.py`) |
| `app/pipeline/`, `app/jenkins/`, `app/kubeflow/`, `app/kserve/` | Pipeline templates and runs, and the three stages they combine |
| `app/notebook/`, `app/gitlab/` | Notebook management and GitLab integration |
| `deploy/local/` | `docker-compose.yml` with PostgreSQL · Redis · ML Metadata server for local runs |
| `deploy/k8s/example/` | Example Kustomize overlay (API · Celery worker · Service · RBAC, placeholders only) |
| `tests/` | Automated tests (Notebook module, `unittest`) |

## State transitions

```
Pipeline run (RunStatus, also used by each stage run)
PENDING      run and stage runs created    request validated against the template version
RUNNING      Celery chain started          devops → kfp → kserve, stages missing from the template are skipped
SUCCEEDED    every stage succeeded         pipeline.succeeded callback, finished_at recorded
FAILED       error=… error_from=…          the failing task (e.g. kfp.poll) stops the chain

Stage → RunStatus (polled every 15 seconds)
DevOps   Jenkins   QUEUED → BUILDING → SUCCESS               → SUCCEEDED, other result or CANCELLED → FAILED
KFP      run state PENDING / RUNNING · CANCELING · PAUSED    → PENDING / RUNNING
                   SUCCEEDED · CANCELED · SKIPPED / FAILED   → SUCCEEDED / FAILED
Serving  isvc      Ready=True → SUCCEEDED, failed modelStatus → FAILED, otherwise RUNNING
```

```
Notebook (status shown to users = operation in progress or failed, otherwise observed state)
CREATING     desired=RUNNING           GitLab project · token · Git Secret → PVCs → Notebook CR
PENDING      Pod not ready yet         also while a restarted Pod comes back
RUNNING      Pod ready                 access route checked, operation=NONE
STOPPING     desired=STOPPED           stop annotation → Pods terminated → STOPPED (CR and PVCs kept)
STARTING     desired=RUNNING           PVCs not mounted elsewhere → stop annotation removed → RUNNING
DELETING     desired=DELETED           CR removed → Pods gone → PVCs per policy (RETAIN/DELETE) → GitLab cleanup → DELETED

FAILED         error=…   e.g. GITLAB_PROJECT_CREATE_FAILED / PVC_IN_USE / NOTEBOOK_RESOURCE_MISSING /
                         CLUSTER_OPERATION_FAILED / OPERATION_TIMEOUT
DELETE_FAILED  error=…   → force-delete: Pods removed with grace period 0, then the normal delete steps
```

`NOTEBOOK_OPERATION_TIMEOUT` (default 300 s) bounds each operation; when it is exceeded the notebook ends with `OPERATION_TIMEOUT`.

## Installation

```bash
# uv (Windows)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# uv (macOS)
brew install uv

uv sync                                   # Python 3.13 environment from uv.lock
source .venv/bin/activate
```

A target cluster needs Kubeflow (Pipelines · Notebooks · Dex/Istio gateway) and KServe.
The build stage needs Jenkins and Harbor, and notebook repositories need GitLab.

## Local runs

```bash
docker compose -f deploy/local/docker-compose.yml up -d   # PostgreSQL :15434 · Redis :6379 · MLMD :8080
cp .env.example .env.local                                # ENV=local reads .env.local

uv run main.py                                            # API server (tables are created unless ENV=prod)
uv run celery -A app.core.celery worker -l info --pool=gevent   # Celery worker that runs pipeline stages
uv run python -m unittest discover -s tests               # tests
```

The API is served under the root path `/wlm`, with OpenAPI docs at `/docs` and `/redoc` unless `ENV=prod`.
With `ENV=local`, Kubernetes is reached through `K8S_HOST`/`K8S_TOKEN` and KFP through a Dex login; otherwise in-cluster credentials are used.

## Pipeline run

A pipeline template version holds up to three stage specs. A run executes them in order as one Celery chain.

```
POST /api/pipeline/run
  └─ PENDING stage runs ── chain ──▶ devops.run → devops.poll        Jenkins job builds images from the notebook's GitLab repo → Harbor
                                   ─▶ kfp.run    → kfp.poll           KFP run of the registered pipeline version
                                   ─▶ kserve.run → kserve.poll        InferenceService from the KFP output model artifact
                                   ─▶ pipeline.succeeded | on error → pipeline.failed
```

- Poll tasks retry every 15 seconds until the stage reaches `SUCCEEDED` or `FAILED`
- The serving stage reads the model URI from the MLMD output artifact named in the template (`model_artifact_component_name` · `model_artifact_param_name`)
- The InferenceService is named `<isvc_name>-v<template version>`

## Notebook reconcile

The API only records the requested state (`desired_state`) and the operation. A background thread started with the app
(`NOTEBOOK_SYNC_SECONDS`, default 10 s) moves each notebook one Kubernetes step per cycle and records the observed state.

- One cycle is one database transaction, and a database lock lets only one WLM Pod reconcile at a time
- Each step is requested once and its result is checked on the next cycle
- A failure is stored as an error code; responses from external systems (tokens, manifests) are not stored or logged
- Setting `NOTEBOOK_NAMESPACE` (or `NOTEBOOK_WORKSPACE_NAMESPACES`) empty disables the reconciler

## Configuration

Settings are read in `app/core/config.py`: `ENV=local` / `dev` loads `.env.<ENV>`, `ENV=prod` reads environment variables only (see `.env.example`).

| Variable | Description |
|---|---|
| `ENV`, `APP_HOST`, `APP_PORT`, `UVICORN_WORKERS` | Runtime mode and API server |
| `DB_HOST`, `DB_PORT`, `DB_USER_NAME`, `DB_PASSWORD`, `DB_DATABASE_NAME` | PostgreSQL |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD` | Celery broker (db 1) · result backend (db 2) |
| `K8S_HOST`, `K8S_TOKEN` | Kubernetes API for `ENV=local` |
| `KFP_HOST`, `KFP_PORT`, `KFP_PATH`, `KFP_FILE_BASE_DIR` | KFP API, and the directory for generated DSL · compiled YAML |
| `MLMD_HOST`, `MLMD_PORT` | ML Metadata gRPC |
| `DEX_USERNAME`, `DEX_PASSWORD` | Dex login for KFP with `ENV=local` |
| `JWT_SECRET_KEY`, `JWT_ALGORITHM` | JWT verification for the authentication middleware |
| `NOTEBOOK_NAMESPACE`, `NOTEBOOK_WORKSPACE_NAMESPACES` | Kubeflow profile namespace(s) for notebooks |
| `NOTEBOOK_IMAGE_SOURCE`, `NOTEBOOK_CONFIGMAP_*`, `NOTEBOOK_IMAGES` | Image catalog from the Kubeflow spawner ConfigMap or a static list |
| `NOTEBOOK_STORAGE_CLASSES`, `NOTEBOOK_MAX_GPU`, `NOTEBOOK_MAX_CPU`, `NOTEBOOK_MAX_MEMORY_GI` | Allowed storage classes · resource limits |
| `NOTEBOOK_SYNC_SECONDS`, `NOTEBOOK_OPERATION_TIMEOUT` | Reconcile interval · operation timeout |
| `NOTEBOOK_PUBLIC_BASE_URL`, `NOTEBOOK_GIT_IMAGE` | IDE launch URL base · git clone init container image |
| `GITLAB_URL`, `GITLAB_API_TOKEN`, `GITLAB_NAMESPACE_*`, `GITLAB_NOTEBOOK_TOKEN_*` | GitLab projects and project access tokens for notebooks |
| `JENKINS_URL`, `JENKINS_USER`, `JENKINS_TOKEN`, `JENKINS_*_CREDENTIALS_ID` | Jenkins API and the credentials used by generated jobs |
| `HARBOR_HOST`, `HARBOR_PORT`, `HARBOR_IP`, `HARBOR_CA_SECRET` | Registry that built images are pushed to |

## Kubernetes

```bash
kubectl create namespace wlm
kubectl -n wlm create secret docker-registry registry-pull \
  --docker-server='<REGISTRY>' --docker-username='<USER>' --docker-password='<PASSWORD>'
kubectl -n wlm create secret generic wlm-secrets \
  --from-literal=db-password='<DB_PASSWORD>' --from-literal=redis-password='<REDIS_PASSWORD>' \
  --from-literal=jwt-secret-key='<JWT_SECRET_KEY>' --from-literal=jenkins-token='<JENKINS_TOKEN>' \
  --from-literal=gitlab-api-token='<GITLAB_API_TOKEN>'

kubectl kustomize deploy/k8s/example      # render and review after replacing <PLACEHOLDER> values
kubectl apply -k deploy/k8s/example       # API · Celery worker · Service · ServiceAccount · KFP/KServe RBAC

sed 's/REPLACE_NOTEBOOK_NAMESPACE/<KUBEFLOW_PROFILE_NAMESPACE>/g' \
  deploy/k8s/example/notebook-role.yaml | kubectl apply -f -          # notebook RBAC in the profile namespace
kubectl apply -f deploy/k8s/example/notebook-catalog-role.yaml        # image catalog ConfigMap read in kubeflow
```

The image is built from `Dockerfile` (`uv sync --frozen --no-dev` → `uv run main.py`); the Celery worker uses the same image with a different command.
With `ENV=prod` the database schema must already exist.

## API

| Method | Path | Description |
|---|---|---|
| `POST` / `GET` | `/api/pipeline/template` | Create · list pipeline templates |
| `POST` / `GET` | `/api/pipeline/template/{pipeline_name}/version` | Create · list template versions |
| `GET` / `DELETE` | `/api/pipeline/template/{pipeline_name}/version/{template_id}` | Template version detail · delete |
| `DELETE` | `/api/pipeline/template/{pipeline_name}` | Delete a template |
| `POST` / `GET` | `/api/pipeline/run` | Start · list pipeline runs |
| `GET` | `/api/pipeline/run/{run_id}` | Run detail with stage runs |
| `GET` | `/api/pipeline/run/mlops-kfp/{stage_run_id}` | KFP stage detail (component runs from MLMD) |
| `GET` | `/api/pipeline/run/mlops-serving/{stage_run_id}` | Serving stage detail |
| `GET` | `/api/serving/model-formats` | Supported KServe model formats |
| `GET` | `/api/notebook-images`, `/api/notebook-volumes`, `/api/notebook-repositories` | Image catalog · reusable PVCs · attachable GitLab repositories |
| `POST` | `/api/notebooks/preview` | Preview a notebook spec |
| `POST` / `GET` | `/api/notebooks` | Create · list notebooks |
| `GET` / `DELETE` | `/api/notebooks/{notebook_id}` | Detail · delete (retain or delete per volume) |
| `POST` | `/api/notebooks/{notebook_id}/start`, `/stop`, `/force-delete`, `/launch` | Start · stop · force delete · IDE URL |

## License

Apache License 2.0. See [LICENSE](LICENSE).
