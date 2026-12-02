<?php

return [

    'handle' => env('ELOQUENT_MCP_HANDLE', 'eloquent'),

    'enabled' => env('ELOQUENT_MCP_ENABLED', true),

    'connection' => env('ELOQUENT_MCP_CONNECTION'),

    'columns_default' => env('ELOQUENT_MCP_COLUMNS_DEFAULT', 'deny'),

    'max_rows' => (int) env('ELOQUENT_MCP_MAX_ROWS', 50),

    'max_string_length' => (int) env('ELOQUENT_MCP_MAX_STRING_LENGTH', 1000),

    'max_execution_ms' => env('ELOQUENT_MCP_MAX_EXECUTION_MS'),

    'log_channel' => env('ELOQUENT_MCP_LOG_CHANNEL'),

    'models' => [
        App\Models\Order::class => [
            'columns' => ['id', 'user_id', 'status', 'total', 'currency', 'refunded_at', 'created_at', 'updated_at', 'deleted_at'],
            'relations' => ['items', 'user'],
            'scopes' => [
                'paid' => 'Orders that count as revenue: paid, not refunded, not placed by a test account.',
                'placedBetween' => 'Orders placed between two dates, inclusive.',
                'refunded' => 'Orders refunded after payment, excluding test accounts.',
            ],
        ],
        App\Models\OrderItem::class => [
            'columns' => ['id', 'order_id', 'product_id', 'quantity', 'price', 'created_at', 'updated_at'],
            'relations' => ['order', 'product'],
        ],
        App\Models\Product::class => [
            'columns' => ['id', 'sku', 'name', 'category', 'price', 'active', 'created_at', 'updated_at', 'deleted_at'],
            'relations' => ['items'],
            'scopes' => ['active' => 'Products currently for sale.'],
        ],
        App\Models\User::class => [
            'columns' => ['id', 'name', 'email', 'country', 'is_test', 'created_at', 'updated_at'],
            'relations' => ['orders'],
            'scopes' => ['joinedBetween' => 'Customers who signed up between two dates, inclusive.'],
        ],
    ],

];
