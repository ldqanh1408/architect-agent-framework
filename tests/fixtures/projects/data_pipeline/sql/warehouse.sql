CREATE TABLE fact_orders (
  order_id BIGINT PRIMARY KEY,
  customer_id BIGINT NOT NULL,
  amount_eur NUMERIC(12,2) NOT NULL,
  ordered_at TIMESTAMP NOT NULL
);

CREATE TABLE dim_customer (
  customer_id BIGINT PRIMARY KEY,
  email TEXT NOT NULL,
  country TEXT,
  deleted_at TIMESTAMP
);

CREATE VIEW daily_revenue AS
SELECT date_trunc('day', ordered_at) AS day, sum(amount_eur) AS revenue FROM fact_orders GROUP BY 1;
