<?php
use Illuminate\Support\Facades\Http;
function run($target) {
    Http::baseUrl('https://billing.example.test/v1')->get('/orders');
    Http::post($target);
    wp_safe_remote_request('https://feeds.example.test', ['method' => 'PATCH']);
    wp_remote_get($target);
    file_get_contents('https://storage.example.test');
    curl_init($target);
    file_get_contents('/dev/example');
}
