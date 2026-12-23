using Acme.Web;

namespace Acme.Sample;

[Route("api/[controller]")]
public class WidgetsController : Controller
{
    [HttpGet("{id}")]
    public Widget Get(int id) => null;

    [Route("search")]
    public Widget Search() => null;
}

[RoutePrefix("api/gadgets")]
public class GadgetsController : GadgetBase
{
    [Route("{id:int}")]
    public Gadget Get(int id) => null;
}

public class Router
{
    public void Setup(Endpoints app)
    {
        app.MapGet("/x", () => "x");
        var g = app.MapGroup("/g");
    }
}
