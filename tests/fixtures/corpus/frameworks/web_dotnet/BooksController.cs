using System.Web.Http;

namespace Library.Api
{
    [RoutePrefix("api/books")]
    public class BooksController : ApiController
    {
        [Route("")]
        public IEnumerable<Book> GetAll() { return null; }

        [Route("{id:int}")]
        [HttpGet]
        public Book Get(int id) { return null; }

        [HttpPost, Route("")]
        public void Create(Book book) { }

        [Route("~/api/authors/{authorId:int}/books")]
        public IEnumerable<Book> ByAuthor(int authorId) { return null; }
    }

    public class ValuesController : ApiController
    {
        public string Get(int id) { return "value"; }
    }
}
