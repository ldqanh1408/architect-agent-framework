using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace Shop.Billing;

[Table("invoices")]
public class Invoice
{
    [Key]
    public int Id { get; set; }

    [Column("invoice_number")]
    public string Number { get; set; }

    public decimal Total { get; set; }

    [NotMapped]
    public string Display => Number;

    public static int Count { get; set; }
}

public class InvoiceLine
{
    public int Id { get; set; }
}
