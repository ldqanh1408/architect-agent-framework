var builder = WebApplication.CreateBuilder(args);
var app = builder.Build();

app.MapGet("/", () => "Hello");
app.MapPost("/orders", (Order order) => Results.Created($"/orders/{order.Id}", order));

var api = app.MapGroup("/api");
var todos = api.MapGroup("/todos");
todos.MapGet("/", () => "all");
todos.MapPut("/{id}", (int id) => id);
api.MapDelete("/cache", () => Results.NoContent());

app.MapMethods("/ping", new[] { "GET", "HEAD" }, () => "pong");
app.Map("/any", () => "any");
app.MapGet(Routes.Health, () => "ok");
app.MapGet("/settings");

app.Run();
