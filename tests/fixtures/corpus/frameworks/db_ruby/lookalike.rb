class Invoice < External::Record
  self.table_name = "fake"
end

create_table "invented" do |t|
  t.string :ignored
end
