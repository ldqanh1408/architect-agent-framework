fn probe() {
    table! { unrelated (id) { id -> Int4, } }
}

#[other(table_name = not_diesel)]
struct Other { id: i32 }
