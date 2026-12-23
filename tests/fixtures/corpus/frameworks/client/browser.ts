const BASE = '/api';
const OTHER = 'https://archive.example.test';
export function run(id: string, target: string) {
  fetch('/orders');
  window.fetch('https://accounts.example.test');
  globalThis.fetch(`${BASE}/orders/${id}`);
  fetch(OTHER, { method: 'DELETE' });
  fetch(target);
  this.fetch('/internal');
}
