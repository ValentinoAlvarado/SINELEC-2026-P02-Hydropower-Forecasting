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
Open notebooks/01_experimentation.ipynb and run cells from top to bottom. It preserves the original data inventory, pipeline audit, baseline experiment and CUDA-gated AutoGluon route. The new SICOES acquisition, Charcani audit and COES wide Bronze–Silver–Gold sections are opt-in through P02_RUN_SICOES_ACQUISITION, P02_RUN_CHARCANI_AUDIT and P02_RUN_COES_WIDE_PIPELINE. Daily Tabular training has its own P02_RUN_DAILY_TABULAR_TRAINING gate. No external acquisition or model fit occurs by default.

COES output remains source-native staging until measurement semantics, point identity, units, availability and licensing are approved. Credentials and session cookies stay local and out of Git and out of the Docker build context.
