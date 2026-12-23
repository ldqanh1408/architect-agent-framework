<?php
use Illuminate\Support\Facades\Schema;

Schema::create('Flights', function (Blueprint $table) {
    $table->id();
    $table->string('label')->nullable();
    $table->morphs('owner');
    $table->timestamps();
    $table->softDeletes('retired_at');
    $table->rememberToken();
    $table->foreignIdFor(User::class);
    $table->index('label');
});

Schema::table('Flights', function (Blueprint $blueprint) {
    $blueprint->foreignId('customer_id')->constrained();
});
