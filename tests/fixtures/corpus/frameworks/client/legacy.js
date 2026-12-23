const $ = require('jquery');
const https = require('node:https');
function Dashboard($http, target) {
  $.ajax('/legacy', { type: 'POST' });
  $.ajax({ url: target, method: 'GET' });
  $http.get('/orders');
  $http({ method: 'PUT', url: target });
  https.get('https://legacy.example.test/ping');
  https.request(target, { method: 'POST' });
  cache.get('/not-http');
}
