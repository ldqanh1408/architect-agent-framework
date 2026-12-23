var builder = WebApplication.CreateBuilder(args);
var app = builder.Build();

var admin = app.MapGroup("/admin").RequireAuthorization();
admin.MapGet("/users", () => "users");
admin.MapGet("/health", () => "ok").AllowAnonymous();

app.MapGet("/secret", () => "secret").RequireAuthorization("AdminPolicy");
app.MapGet("/open", () => "open");

app.Run();
