use acme_router::{get, Router};

// The Axum call shapes on a router that is not Axum: nothing is read.
fn app() -> Router {
    Router::new()
        .route("/", get(root))
        .nest("/api", api())
}

fn api() -> Router {
    Router::new().route("/items", get(items).post(create))
}
