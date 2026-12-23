<?php

use App\Http\Controllers\PhotoController;
use App\Http\Controllers\UserController;
use Illuminate\Support\Facades\Route;

Route::get('/', function () {
    return view('welcome');
});
Route::post('users', [UserController::class, 'store']);
Route::any('/proxy', [UserController::class, 'proxy']);
Route::match(['get', 'POST'], '/search', [UserController::class, 'search']);
Route::middleware('auth')->delete('/session', [UserController::class, 'logout']);

Route::prefix('admin')->middleware('auth')->group(function () {
    Route::get('/users/{user}', [UserController::class, 'show']);
    Route::prefix('reports')->group(function () {
        Route::patch('{report}', [UserController::class, 'update']);
    });
    Route::resource('photos', PhotoController::class);
});

Route::resource('albums', PhotoController::class)->only(['show', 'index']);
Route::resource('videos', PhotoController::class)->except(['destroy']);
Route::apiResource('tags', PhotoController::class);
Route::resource('photos.comments', PhotoController::class);
Route::get($path, [UserController::class, 'dynamic']);
