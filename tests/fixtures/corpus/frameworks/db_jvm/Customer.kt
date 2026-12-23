package com.example.crm

import jakarta.persistence.Column
import jakarta.persistence.Embeddable
import jakarta.persistence.Entity
import jakarta.persistence.Id
import jakarta.persistence.Table
import jakarta.persistence.Transient
import org.springframework.data.repository.CrudRepository

@Entity
@Table(name = "customers")
class Customer(
    @Id val id: Long,
    @Column(name = "full_name") val name: String,
) {
    var email: String = ""

    @Transient
    var cached: String = ""

    companion object {
        const val KIND = "customer"
    }
}

@Entity
class Lead(@Id val id: Long, val source: String)

@Embeddable
class Address(val street: String, @Column(name = "zip_code") val zip: String)

interface CustomerRepository : CrudRepository<Customer, Long>
