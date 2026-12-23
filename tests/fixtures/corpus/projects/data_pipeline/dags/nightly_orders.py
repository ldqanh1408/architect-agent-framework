"""Airflow DAG: extract order exports, transform, load into the warehouse."""

from airflow import DAG
from airflow.operators.python import PythonOperator
from datetime import datetime

from pipeline.extract import extract_orders
from pipeline.transform import clean_orders
from pipeline.load import load_warehouse

with DAG("nightly_orders", start_date=datetime(2026, 1, 1), schedule="0 2 * * *", catchup=False) as dag:
    extract = PythonOperator(task_id="extract", python_callable=extract_orders)
    transform = PythonOperator(task_id="transform", python_callable=clean_orders)
    load = PythonOperator(task_id="load", python_callable=load_warehouse)
    extract >> transform >> load
