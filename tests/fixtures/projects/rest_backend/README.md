# Orders API

A small REST backend that lets a shop create orders, list them and mark them paid.
It is the sample used to check that the runtime can document a real service.

## Run

    pip install -r requirements.txt
    uvicorn app.main:app

## Endpoints

- `GET /orders` lists orders.
- `POST /orders` creates an order for a customer.
- `POST /orders/{order_id}/pay` marks an order as paid.
