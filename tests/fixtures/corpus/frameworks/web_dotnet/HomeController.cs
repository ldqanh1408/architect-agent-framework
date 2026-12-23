using Microsoft.AspNetCore.Mvc;

namespace Shop.Web.Controllers;

public abstract class BaseController : Controller
{
}

public class HomeController : Controller
{
    public IActionResult Index() => View();
}

public class AccountController : Controller
{
    public IActionResult Login() => View();

    [HttpPost]
    public IActionResult Logout() => RedirectToAction("Index", "Home");
}

public class CartController : Controller
{
    public IActionResult Show() => View();
}
