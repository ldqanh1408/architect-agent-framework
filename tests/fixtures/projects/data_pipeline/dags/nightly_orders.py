"""Airflow DAG: extract order exports, transform, load into the warehouse."""

from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator

from pipeline.extract import extract_orders
from pipeline.load import load_warehouse
from pipeline.transform import clean_orders

with DAG("nightly_orders", start_date=datetime(2026, 1, 1), schedule="0 2 * * *", catchup=True) as dag:
    t_extract = PythonOperator(task_id="extract", python_callable=extract_orders)
    t_transform = PythonOperator(task_id="transform", python_callable=clean_orders)
    t_load = PythonOperator(task_id="load", python_callable=load_warehouse)
    t_extract >> t_transform >> t_load
