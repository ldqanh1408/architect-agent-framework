class CreateCarts < ActiveRecord::Migration[8.0]
  def change
    create_table :shopping_carts do |t|
      t.string :buyer
    end
  end
end
