FROM apache/airflow:2.10.5-python3.12

USER root
COPY Graphs/entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh && mkdir -p /opt/airflow/dags /opt/airflow/logs /opt/airflow/data && chown -R airflow:0 /opt/airflow

USER airflow
COPY --chown=airflow:0 Graphs/jinvexa /opt/airflow/dags/jinvexa

ENV AIRFLOW_HOME=/opt/airflow
ENV AIRFLOW__CORE__DAGS_FOLDER=/opt/airflow/dags
ENV AIRFLOW__CORE__EXECUTOR=SequentialExecutor
ENV AIRFLOW__DATABASE__SQL_ALCHEMY_CONN=sqlite:////opt/airflow/data/airflow.db
ENV AIRFLOW__CORE__LOAD_EXAMPLES=False
ENV AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=False
ENV AIRFLOW__API__AUTH_BACKENDS=airflow.api.auth.backend.basic_auth,airflow.api.auth.backend.session
ENV AIRFLOW__WEBSERVER__EXPOSE_CONFIG=False
ENV AIRFLOW__SCHEDULER__DAG_DIR_LIST_INTERVAL=15
ENV AIRFLOW__CORE__PARALLELISM=2
ENV AIRFLOW__CORE__MAX_ACTIVE_TASKS_PER_DAG=2

EXPOSE 8080

ENTRYPOINT ["/entrypoint.sh"]
