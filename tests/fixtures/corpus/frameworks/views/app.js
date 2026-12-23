app.config(function ($routeProvider, $stateProvider) {
  $routeProvider
    .when("/orders", { templateUrl: "orders.html" })
    .when("/orders/:id", { templateUrl: "detail.html" })
    .otherwise({ redirectTo: "/orders" });

  $stateProvider
    .state("cart", { url: "/cart", templateUrl: "cart.html" })
    .state({ name: "checkout", url: "/checkout" });
});
