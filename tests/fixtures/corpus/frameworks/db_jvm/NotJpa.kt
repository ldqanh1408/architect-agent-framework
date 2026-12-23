package com.example.plain

import com.example.annotations.Entity
import com.example.annotations.Table

@Entity
@Table(name = "customers")
class Customer(val id: Long)

interface Customers : CrudRepository<Customer, Long>
