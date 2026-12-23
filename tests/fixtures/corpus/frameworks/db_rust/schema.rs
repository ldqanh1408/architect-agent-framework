diesel::table! {
    #[sql_name = "Orders"]
    orders (id) {
        id -> Int4,
        #[sql_name = "customer-id"]
        customer_id -> Int4,
        label -> Nullable<Text>,
    }
}

#[derive(Queryable)]
#[diesel(table_name = orders)]
struct Order { id: i32 }

#[macro_use]
extern crate diesel;

table! { payments (id) { id -> Int4, amount -> Numeric, } }
