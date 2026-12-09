<?php

namespace App\Models;

use App\Enums\OrderStatus;
use Illuminate\Database\Eloquent\Attributes\Scope;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Database\Eloquent\Relations\HasMany;
use Illuminate\Database\Eloquent\SoftDeletes;
use Illuminate\Support\Carbon;

class Order extends Model
{
    use SoftDeletes;

    protected $hidden = ['card_token'];

    protected function casts(): array
    {
        return [
            'status' => OrderStatus::class,
            'total' => 'decimal:3',
            'delivery_address' => 'encrypted',
            'refunded_at' => 'datetime',
        ];
    }

    public function scopePaid(Builder $query): void
    {
        $query->where('status', OrderStatus::Paid)->whereNull('refunded_at')->whereHas('user');
    }

    public function scopeRefunded(Builder $query): void
    {
        $query->whereNotNull('refunded_at')->whereHas('user');
    }

    #[Scope]
    protected function placedBetween(Builder $query, string $from, string $to): void
    {
        $query->whereBetween('created_at', [Carbon::parse($from)->startOfDay(), Carbon::parse($to)->endOfDay()]);
    }

    public function user(): BelongsTo
    {
        return $this->belongsTo(User::class);
    }

    public function items(): HasMany
    {
        return $this->hasMany(OrderItem::class);
    }
}
