<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\HasMany;

class User extends Model
{
    protected $hidden = ['password'];

    protected function casts(): array
    {
        return [
            'phone' => 'encrypted',
            'is_test' => 'boolean',
        ];
    }

    protected static function booted(): void
    {
        static::addGlobalScope('real', fn (Builder $query) => $query->where('users.is_test', false));
    }

    public function scopeJoinedBetween(Builder $query, string $from, string $to): void
    {
        $query->whereBetween('created_at', [$from, $to]);
    }

    public function orders(): HasMany
    {
        return $this->hasMany(Order::class);
    }
}
