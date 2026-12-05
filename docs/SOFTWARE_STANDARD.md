# Aplicación del estándar de ingeniería de software SINELEC 2026

- Paquete instalable con `src/` y `pyproject.toml`.
- Un único notebook: `notebooks/01_experiment.ipynb`; su función es invocar el pipeline y mostrar resultados.
- Scripts CLI delgados; configuración externa YAML.
- Python objetivo 3.13.2. La restricción del proyecto admite Python >=3.13,<3.14; el runtime debe registrar la versión exacta.
- PyTorch opcional, no dependencia base. CUDA debe detectarse explícitamente; CPU es fallback.
- No se incorpora torchvision.
- Los datos brutos se excluyen de Git y se conservan sin modificar.
- Cada corrida escribe manifiesto JSON con run_id, configuración, hashes, commit y versión Python.
- Las pruebas sintéticas verifican lógica, no constituyen validación empírica.
- No declarar una fase validada hasta ejecutar pytest, scripts y notebook en el entorno .venv real y adjuntar logs.

## Estado de conformidad
PASS: estructura src/scripts/configs/notebooks/tests/data/outputs; notebook único; YAML externo; .gitignore de datos brutos; manifiesto de corrida.
HOLD: creación/activación de .venv local, resolución de dependencias y wheels para Python 3.13.2, import test, pytest real, ejecución de notebook y CLI en máquina del proyecto.
HOLD: backtesting, modelos y métricas reales hasta recibir datasets hidroeléctricos auditados.
