FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 NVIDIA_VISIBLE_DEVICES=all NVIDIA_DRIVER_CAPABILITIES=compute,utility
WORKDIR /workspace
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 git && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --upgrade pip setuptools wheel \
    && python -m pip install --index-url https://download.pytorch.org/whl/cu128 torch==2.10.0 torchvision==0.25.0 \
    && python -m pip install "jupyterlab>=4.2,<5" "ipykernel>=6.29" "python-dotenv>=1.0"
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install -e ".[dev,autogluon-timeseries]"
EXPOSE 8888
CMD ["sh","-c","jupyter lab --ip=0.0.0.0 --port=8888 --no-browser --allow-root --ServerApp.token=\"$JUPYTER_TOKEN\""]
