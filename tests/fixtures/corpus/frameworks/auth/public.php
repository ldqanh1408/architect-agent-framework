<?php

use Illuminate\Support\Facades\Route;

Route::middleware('web')->group(function () {
    Route::get('/about', fn () => 'about');
});
Route::get('/status', fn () => 'ok')->middleware('throttle:60,1');
