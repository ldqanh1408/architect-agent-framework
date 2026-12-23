package db

type Invoice struct {
	Amount int
}

func (Invoice) TableName() string { return "fake" }
