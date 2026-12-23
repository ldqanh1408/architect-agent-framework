ActiveRecord::Schema[8.0].define(version: 2026_01_01) do
  create_table "Orders", primary_key: :order_number do |t|
    t.decimal "total"
    t.references :buyer, polymorphic: true
    t.timestamps
    t.index ["total"]
  end
  create_table :order_labels, id: false do |t|
    t.belongs_to "order"
    t.string :label
  end
end
