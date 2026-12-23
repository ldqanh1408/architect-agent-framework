package com.example.shop;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.OneToMany;
import jakarta.persistence.Table;
import jakarta.persistence.Transient;
import java.util.List;

@Entity
@Table(name = "orders", schema = "shop")
public class Order {
    public static final String KIND = "order";

    @Id
    private Long id;

    @Column(name = "customer_ref", nullable = false)
    private String customer;

    private int quantity;

    @Transient
    private String cached;

    @OneToMany(mappedBy = "order")
    private List<OrderLine> lines;
}

@Entity
class OrderLine {
    @Id
    private Long id;

    private String sku;
}

@Entity(name = "Shipment")
class ShipmentRecord {
    @Id
    private Long id;
}

@Entity
@Table(name = ShopTables.INVOICES)
class Invoice {
    @Id
    private Long id;
}
