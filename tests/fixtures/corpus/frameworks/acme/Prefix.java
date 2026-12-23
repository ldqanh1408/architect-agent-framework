package app;

import com.acme.web.Get;

@Path("/api/")
class Orders {
  @Get("/x")
  void x() {}

  @Get("~/health")
  void health() {}
}
