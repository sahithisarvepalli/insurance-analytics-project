# Airflow image with the project's pipeline packages installed once, at build
# time, instead of on every container start.
#
# The packages go in their own virtual environment. Airflow 2.10 needs
# SQLAlchemy 1.4, but the pipeline (src/) needs SQLAlchemy 2.x, so they cannot
# share one Python environment. The DAG runs tasks with PIPELINE_PYTHON.
FROM apache/airflow:2.10.4-python3.11

COPY requirements.txt requirements-lock.txt /tmp/
RUN PIP_USER=false python -m venv /home/airflow/pipeline-venv \
    && PIP_USER=false /home/airflow/pipeline-venv/bin/pip install --no-cache-dir \
        -c /tmp/requirements-lock.txt -r /tmp/requirements.txt
