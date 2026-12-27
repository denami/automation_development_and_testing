from datetime import datetime, timezone, timedelta
from airflow import DAG
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.providers.cncf.kubernetes.secret import Secret
from airflow.models import Variable

with DAG(
    "credit_training",
    schedule="0 3 * * *",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10)},
) as dag:
    KubernetesPodOperator(
        task_id="monitor_and_train",
        name="credit-training",
        namespace="airflow",
        image=Variable.get("credit_tools_image", default_var="credit-tools:dev"),
        secrets=[Secret("env", None, "credit-training")],
        env_vars={
            "RUN_DAY": "{{ ds }}",
            "FORCE": "{{ dag_run.conf.get('force', 'false') }}",
        },
        cmds=["python", "-m", "src.training.pipeline"],
        get_logs=True,
        on_finish_action="delete_pod",
    )
