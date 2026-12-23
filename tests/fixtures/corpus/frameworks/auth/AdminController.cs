using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

[Authorize]
[Route("admin")]
public class AdminController : ControllerBase
{
    [HttpGet("users")]
    public string Users() => "users";

    [AllowAnonymous]
    [HttpGet("health")]
    public string Health() => "ok";
}

[Route("items")]
public class ItemsController : ControllerBase
{
    [Authorize(Roles = "Editor")]
    [HttpPost]
    public string Create() => "created";

    [HttpGet("public")]
    public string Public() => "open";
}
