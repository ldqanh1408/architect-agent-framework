using System.Data.Entity;

namespace Legacy.Data
{
    public class LegacyContext : DbContext
    {
        public DbSet<Customer> Customers { get; set; }

        public DbSet<Product> Products { get; set; }
    }
}
