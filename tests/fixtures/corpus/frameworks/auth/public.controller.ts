import { Controller, Get, UseGuards } from '@nestjs/common';

@Controller('health')
export class HealthController {
  @Get()
  check(): string {
    return 'ok';
  }
}
