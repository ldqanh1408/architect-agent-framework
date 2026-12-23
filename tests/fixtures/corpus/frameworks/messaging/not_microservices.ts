import { EventEmitter } from 'events';

export class NotMicroservices {
  constructor(private readonly emitter: EventEmitter) {}

  handle(data: unknown): void {
    this.emitter.emit('local.event', data);
  }
}
