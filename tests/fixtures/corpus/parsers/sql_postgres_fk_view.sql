-- PostgreSQL: three foreign-key forms, a view, dollar-quoted bodies and an enum type.
CREATE TABLE orders (
  id int PRIMARY KEY,
  customer_id int REFERENCES customers(id)
);
CREATE TABLE a (
  id int,
  FOREIGN KEY (id) REFERENCES b(c)
);
ALTER TABLE x ADD CONSTRAINT fk FOREIGN KEY (y) REFERENCES z(w);
CREATE OR REPLACE VIEW v AS
  SELECT id, customer_id FROM orders;
CREATE FUNCTION f() RETURNS void AS $fn$
BEGIN
  CREATE TABLE ghost (id int);
END
$fn$ LANGUAGE plpgsql;
CREATE FUNCTION add_one(int) RETURNS int AS $$ SELECT $1 + 1 $$ LANGUAGE sql;
CREATE TYPE mood AS ENUM ('sad', 'ok');
