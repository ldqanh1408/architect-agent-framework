CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL
);

CREATE VIEW active_orders AS
SELECT id, customer_id, status
FROM orders
WHERE status NOT IN ('cancelled', 'archived');

CREATE FUNCTION normalize_order_status(raw_status TEXT)
RETURNS TEXT
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN lower(trim(raw_status));
END;
$$;
