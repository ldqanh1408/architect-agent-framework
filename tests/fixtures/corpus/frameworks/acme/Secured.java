package app;

import com.acme.web.Get;

@Authenticated
class Secured {
  @Get("/s")
  void s() {}

  @Public
  @Get("/p")
  void p() {}
}
