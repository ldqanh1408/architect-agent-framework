import { Controller } from '@nestjs/common';
import { ClientProxy, ClientProxyFactory, EventPattern, MessagePattern, Transport } from '@nestjs/microservices';

const directClient = ClientProxyFactory.create({ transport: Transport.TCP });

@Controller()
export class MathController {
  constructor(private readonly client: ClientProxy) {}

  @MessagePattern('math.sum')
  sum(data: number[]): number {
    this.client.emit('math.summed', data);
    directClient.send('audit.log', data);
    return data.reduce((a, b) => a + b, 0);
  }

  @EventPattern('order.created')
  onOrderCreated(payload: unknown): void {
    this.client.send(DYNAMIC_CMD, payload);
  }

  @MessagePattern({ cmd: 'multiply' })
  multiply(data: number[]): number {
    return data.reduce((a, b) => a * b, 1);
  }
}
