package com.example.plain;

import com.example.annotations.Entity;
import com.example.annotations.Table;

@Entity
@Table(name = "orders")
public class NotJpa {
    private Long id;
}

interface Orders extends JpaRepository<NotJpa, Long> {}
