<?php
use Illuminate\Database\Eloquent\Model;
use Illuminate\Foundation\Auth\User as Authenticatable;

class Flight extends Model
{
    protected $table = 'Flights';
    protected $fillable = ['ignore'];
}

class Member extends Authenticatable
{
}
