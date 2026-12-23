package db

import "gorm.io/gorm"

type Invoice struct {
	gorm.Model
	Reference string
	Amount int `json:"amount" gorm:"column:Total;not null"`
}

func (*Invoice) TableName() string { return "InvoiceRows" }

type Audit struct {
	gorm.Model
	Note string
}

type Purchase struct {
	Label string
}

type Plain struct {
	Label string
}

func migrate(db *gorm.DB) {
	db.AutoMigrate(&Invoice{}, &Purchase{})
}
