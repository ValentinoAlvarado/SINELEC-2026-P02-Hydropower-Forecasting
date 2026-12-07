# P02 notebook container

## Runtime
The image uses PyTorch 2.10 with CUDA 12.8 and JupyterLab. Compose mounts the repository at `/workspace`, exposes Jupyter on port 8888, and requests all NVIDIA GPUs. GPU visibility depends on Docker Desktop GPU passthrough and a compatible host NVIDIA driver. Verify `torch.cuda.is_available()` inside the running container; do not infer GPU availability from the image tag.

## Start (PowerShell)
```powershell
Copy-Item .env.example .env
# Edit .env: set a strong JUPYTER_TOKEN and COES_COMPANIES.
docker compose build
docker compose up -d
docker compose logs -f p02-notebook
```
Open `http://localhost:8888` and authenticate with the local token in `.env`.

## Stop
```powershell
docker compose down
```

## Workflow
Open `notebooks/01_experimentation.ipynb` and run cells from top to bottom. The notebook delegates acquisition and validation to scripts. COES output remains raw interval staging: no daily MWh conversion, model fitting, or scientific claim is authorized until measurement semantics, point identity, availability and licensing are approved. Credentials and session cookies stay local and out of Git.
