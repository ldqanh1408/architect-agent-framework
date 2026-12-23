using Microsoft.AspNetCore.Mvc;

namespace Shop.Api;

[ApiController]
[Route("api/[controller]")]
public class OrdersController : ControllerBase
{
    [HttpGet]
    public IActionResult List() => Ok();

    [HttpGet("{id:int}")]
    public IActionResult Get(int id) => Ok(id);

    [HttpPost]
    [Route("~/orders/import")]
    public IActionResult Import() => Ok();

    [Route("search")]
    public IActionResult Search() => Ok();

    [AcceptVerbs("PUT", "PATCH", Route = "{id:int}")]
    public IActionResult Update(int id) => Ok(id);

    [HttpDelete("/admin/orders/{id}")]
    public IActionResult Delete(int id) => Ok(id);

    [HttpGet(Routes.Archive)]
    public IActionResult Archive() => Ok();

    public IActionResult Helper() => Ok();
}
