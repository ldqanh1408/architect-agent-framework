import axios from 'axios';
const root = 'https://billing.example.test/v1';
const billing = axios.create({ baseURL: root });
export function run(target: string) {
  billing.get('/invoices');
  axios.post('/checkout', {});
  billing.request({ url: target, method: 'PUT' });
  cache.get('/fake');
}
