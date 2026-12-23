use axum::{
    extract::Path,
    routing::{get, patch, post, put},
    Router,
};

#[tokio::main]
async fn main() {
    let users = Router::new()
        .route("/", get(list_users).post(create_user))
        .route("/{id}", get(show_user).delete(delete_user));

    let app = Router::new()
        .route("/", get(root))
        .route("/health", axum::routing::any(health))
        .route(
            "/fetch",
            get(|| async {
                let client = reqwest::Client::new();
                client.get("http://example.com").send().await
            }),
        )
        .nest("/users", users)
        .nest("/admin", admin_routes())
        .nest(
            "/v1",
            Router::new().route("/items/{item_id}", put(update_item).patch(patch_item)),
        );

    let listener = tokio::net::TcpListener::bind("0.0.0.0:3000").await.unwrap();
    axum::serve(listener, app).await.unwrap();
}

fn admin_routes() -> Router {
    Router::new().route("/stats", get(stats))
}

async fn root() -> &'static str {
    "ok"
}
