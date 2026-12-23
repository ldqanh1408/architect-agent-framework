import { Controller, Get } from "./decorators";

@Controller("cats")
export class CatsController {
  @Get(":id")
  findOne() {
    return {};
  }
}
