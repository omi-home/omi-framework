# .NET backend

Defaults: .NET 8+, ASP.NET Core minimal APIs, EF Core scaffolded database-first (Npgsql
for PostgreSQL), `ILogger<T>`, xUnit. Existing project choices win.

## Layout

```
api/
  Api.sln
  src/<App>/                         e.g. src/ShopApi/
    ShopApi.csproj
    Program.cs                       entry point: wiring only
    Features/
      Orders/
        OrdersEndpoints.cs           MapOrders(): routes, request/response mapping
        OrderService.cs              business rules
        OrderRepository.cs           EF Core queries for this feature
        OrderDtos.cs                 request and response records
    Shared/
      Data/ShopDbContext.cs          scaffolded (see below)
      Data/Entities/Order.cs         scaffolded entity classes
      Errors/ProblemMapping.cs
    Properties/launchSettings.json
  tests/
    ShopApi.Tests/
      ShopApi.Tests.csproj
      Features/Orders/OrderServiceTests.cs  OrdersEndpointsTests.cs
```

Every `.cs` file is under `src/<App>/Features/<Feature>/`, `src/<App>/Shared/`,
`src/<App>/Properties/`, or is `src/<App>/Program.cs` (omi-check). Files and folders
PascalCase; `src/` and `tests/` stay lowercase. Namespaces follow folders
(`ShopApi.Features.Orders`).

## Entry and wiring

```csharp
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddDbContext<ShopDbContext>(o =>
    o.UseNpgsql(builder.Configuration.GetConnectionString("ShopDb")));
builder.Services.AddScoped<OrderRepository>();
builder.Services.AddScoped<OrderService>();
builder.Services.AddProblemDetails();

var app = builder.Build();
app.UseExceptionHandler();
app.MapOrders();
app.Run();

public partial class Program { }   // lets WebApplicationFactory<Program> reach it in tests
```

Each feature has a static `MapOrders(this IEndpointRouteBuilder app)` that creates a
`MapGroup("/orders")` and registers its endpoints. Return `TypedResults` (`Ok`,
`NotFound`, `ValidationProblem`).

## Config, errors, logging

- Configuration from `appsettings.json` overridden by environment variables
  (`ConnectionStrings__ShopDb`); bind a section to an options record with
  `ValidateOnStart()` for required values. Secrets never go in `appsettings.json`.
- A service returns a result or throws a feature exception (`OrderNotFoundException`);
  `Shared/Errors/ProblemMapping.cs` maps exceptions to ProblemDetails status codes.
- Inject `ILogger<T>`; use message templates (`"Order {OrderId} placed", id`), not
  string interpolation.

## Data access from the database project

EF Core database-first: the database project owns the schema, EF Core never migrates it.
Scaffold from a database that the project was deployed to (a local or test one):

```bash
# once: the tool and the design-time package the tool needs in the app project
dotnet new tool-manifest && dotnet tool install dotnet-ef
dotnet add src/ShopApi package Microsoft.EntityFrameworkCore.Design

# from src/ShopApi, with ConnectionStrings__ShopDb set in the environment or user secrets
dotnet ef dbcontext scaffold "Name=ConnectionStrings:ShopDb" Npgsql.EntityFrameworkCore.PostgreSQL \
  --context ShopDbContext --context-dir Shared/Data --output-dir Shared/Data/Entities \
  --namespace ShopApi.Shared.Data.Entities --context-namespace ShopApi.Shared.Data \
  --no-onconfiguring --force
```

`--no-onconfiguring` matters: without it the context hard-wires Npgsql in
`OnConfiguring`, which clashes with `AddDbContext` in `Program.cs` and with any test
that swaps the provider. `COMMENT ON` text becomes XML doc comments on the entities.
Re-run it after each schema change (the `database` skill deploys the change first). Put
hand-written additions in `partial` classes in separate files so `--force` keeps them.
No `dotnet ef migrations` in a new project.

## Tests

`dotnet test` from the solution folder. Tests in `tests/<App>.Tests/`, mirroring
`Features/`. Service tests with a fake or an in-memory repository; endpoint tests with
`WebApplicationFactory<Program>`.
