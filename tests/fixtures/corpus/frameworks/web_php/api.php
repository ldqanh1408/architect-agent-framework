<?php

use App\Http\Controllers\OrderController;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Route;

Route::get('/user', function (Request $request) {
    return $request->user();
})->middleware('auth:sanctum');

Route::prefix('v1')->group(function () {
    Route::put('orders/{order}', [OrderController::class, 'update']);
    Route::apiResource('orders', OrderController::class);
});
Route::resource('carts', OrderController::class);
Route::apiResource('invoices', OrderController::class)->only(['index']);
