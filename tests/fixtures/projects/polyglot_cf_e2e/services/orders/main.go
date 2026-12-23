package main

import (
	"net/http"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"
)

type OrderRecord struct {
	gorm.Model
	CustomerID string
	Status     string
}

func (OrderRecord) TableName() string {
	return "order_records"
}

func registerRoutes(r *gin.Engine) {
	v1 := r.Group("/v1")
	v1.GET("/orders", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{"items": []string{}})
	})
}
