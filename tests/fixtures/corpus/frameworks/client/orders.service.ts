import { HttpClient } from '@angular/common/http';
import { inject } from '@angular/core';
export class Orders {
  private http = inject(HttpClient);
  constructor(private readonly secondary: HttpClient) {}
  send(target: string) {
    this.http.get('/orders');
    this.secondary.post('https://shipping.example.test', {});
    this.http.get(target);
    this.cache.get('/not-http');
  }
}
