<?php

namespace Acme\Routing;

use Acme\Routing\Route;

// The Laravel and WordPress call shapes outside a Laravel route file and without register_rest_route: nothing is read.
Route::get('/', [HomeController::class, 'index']);
Route::resource('photos', PhotoController::class);
Route::prefix('admin')->group(function () {
    Route::post('/users', [UserController::class, 'store']);
});
$router->register_rest_route('acme/v1', '/items', array('methods' => 'GET'));
