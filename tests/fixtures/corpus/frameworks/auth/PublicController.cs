using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

[Route("public")]
public class PublicController : ControllerBase
{
    [HttpGet("info")]
    public string Info() => "info";
}
