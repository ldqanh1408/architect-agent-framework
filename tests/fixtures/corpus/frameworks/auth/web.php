<?php

use Illuminate\Support\Facades\Route;

Route::middleware('auth')->group(function () {
    Route::get('/dashboard', fn () => 'dash');
    Route::post('/settings', fn () => 'saved');
});

Route::get('/profile', fn () => 'profile')->middleware(['web', 'auth:sanctum']);
Route::post('/posts', fn () => 'ok')->middleware('can:create,post');
Route::middleware('auth.basic')->get('/basic', fn () => 'basic');
Route::get('/public', fn () => 'public');
Route::get('/throttled', fn () => 'limited')->middleware('throttle:60,1');
