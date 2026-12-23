<?php
use Other\Library\Model;
class Fake extends Model
{
    protected $table = 'fake';
}

Schema::create('fake', function ($table) {
    $table->string('ghost');
});
