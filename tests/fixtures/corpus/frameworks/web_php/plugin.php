<?php
/**
 * Plugin Name: My Plugin
 */

add_action('rest_api_init', function () {
    register_rest_route('myplugin/v1', '/author/(?P<id>\d+)', array(
        'methods' => WP_REST_Server::READABLE,
        'callback' => 'my_awesome_func',
    ));
    register_rest_route('myplugin/v1', '/posts', array(
        array(
            'methods' => 'GET, POST',
            'callback' => 'my_posts',
        ),
        array(
            'methods' => WP_REST_Server::EDITABLE,
            'callback' => 'my_edit',
        ),
    ));
    register_rest_route('myplugin/v1', 'tags', array(
        'methods' => array('DELETE'),
        'callback' => 'my_tags',
    ));
    register_rest_route('myplugin/v1', '/ping', array(
        'callback' => 'my_ping',
    ));
    register_rest_route('myplugin/v1', '/dynamic', array(
        'methods' => $methods,
        'callback' => 'my_dynamic',
    ));
});
