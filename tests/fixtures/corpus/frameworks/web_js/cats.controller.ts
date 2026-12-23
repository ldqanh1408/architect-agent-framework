import { Controller, Get, Post as Create, All, UseGuards } from "@nestjs/common";

@Controller("cats")
export class CatsController {
  @Get()
  findAll() {
    return [];
  }

  @Get(":id")
  @UseGuards(AuthGuard)
  findOne() {
    return {};
  }

  @Create()
  create() {}

  @All("any")
  anything() {}

  helper() {}
}
