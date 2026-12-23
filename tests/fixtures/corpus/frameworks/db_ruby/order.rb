class Order < ApplicationRecord
  self.table_name = "SalesOrders"
  attr_accessor :unused
end

class Receipt < ActiveRecord::Base
end

class ApplicationRecord < ActiveRecord::Base
  self.abstract_class = true
end
