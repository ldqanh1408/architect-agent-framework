import { Controller, Get, Post, UseGuards } from '@nestjs/common';

@UseGuards(AuthGuard)
@Controller('cats')
export class CatsController {
  @Get()
  findAll(): string {
    return 'cats';
  }
}

@Controller('public')
export class PublicController {
  @UseGuards(RolesGuard)
  @Post('secret')
  createSecret(): string {
    return 'secret';
  }

  @Get('open')
  open(): string {
    return 'open';
  }
}
