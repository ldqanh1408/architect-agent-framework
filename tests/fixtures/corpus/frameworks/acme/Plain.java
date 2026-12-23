package app;

@Authenticated
class Plain {
  @Public
  @Get("/x")
  void x() {}
}
