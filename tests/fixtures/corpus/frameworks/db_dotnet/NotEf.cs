using Shop.Storage;

namespace Shop.Lookalike;

[Table("orders")]
public class OrderContext : DbContext
{
    public DbSet<Order> Orders { get; set; }
}
