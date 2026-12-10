# P02 notebook container

## Runtime
The image uses PyTorch 2.10 with CUDA 12.8 and JupyterLab. Compose mounts the repository at /workspace, exposes Jupyter on port 8888, and requests all NVIDIA GPUs. GPU visibility depends on Docker Desktop GPU passthrough and a compatible host NVIDIA driver. Verify torch.cuda.is_available() inside the running container; do not infer GPU availability from the image tag.

## Start (PowerShell)
- Copy-Item .env.example .env
- Edit .env: set a strong JUPYTER_TOKEN, COES_COMPANIES and (only if required) COES_COOKIE.
- docker compose build
- docker compose up -d
- docker compose logs -f p02-notebook

Open http://localhost:8888 and authenticate with the local token in .env.

## Stop
Run docker compose down.

## Workflow

The repository has exactly three experiment notebooks. Reusable transformations remain in tested modules and scripts; notebooks orchestrate and interpret them.

1. `notebooks/01_raw_bronze_silver.ipynb` — COES 15-minute RAW→BRONZE→SILVER plus SICOES technical-sheet acquisition, extraction, 44-attribute profile and engineering assessment. The SICOES acquisition flag is `RUN_COES_ACQUISITION`; it is enabled by default for a clean-clone reproduction. The Charcani CDispatch audit is opt-in through `RUN_CHARCANI_AUDIT=True` and reads only local RAW JSON. The 15-minute branch skips cleanly when its five local partitions are unavailable.
2. `notebooks/02_silver_gold.ipynb` — COES series readiness screening, candidate-series audit/review, and the Gold metrological gate. Screening runs only when Silver products exist; the crosswalk-driven audit is skipped when its local crosswalk is unavailable. Gold remains HOLD until the target contract passes.
3. `notebooks/03_gold_model_evaluation.ipynb` — baseline readiness, optional experiment and CUDA-gated AutoGluon training/evaluation. Training remains disabled by default.\n\nNotebook 02 also runs the local PISCO-ARNOVIC graph and exploratory external-link geometry audits when their RAW GeoPackages and topology outputs exist. Geometry distances are descriptive only; no arbitrary threshold or hydrological PASS is inferred.

Run the notebooks in order. Their reusable logic stays in tested scripts; notebooks orchestrate those scripts and display pandas DataFrames. RAW, intermediate CSVs and generated manifests remain local and outside Git. No external training run is started by opening the notebooks.

COES output remains source-native staging until measurement semantics, point identity, units, availability and licensing are approved. Credentials and session cookies stay local and out of Git and out of the Docker build context.
