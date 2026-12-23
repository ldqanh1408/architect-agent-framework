from django.urls import include, path, re_path

from . import views

urlpatterns = [
    path("", views.index),
    path("orders/<int:pk>/", views.order_detail),
    re_path(r"^archive/(?P<year>[0-9]{4})/$", views.archive),
    path(
        "api/",
        include(
            [
                path("items/", views.items),
                path("items/<slug:slug>/", views.item),
            ]
        ),
    ),
    path("blog/", include("blog.urls")),
]

urlpatterns += [path("extra/", views.extra)]

other_patterns = [path("ignored/", views.index)]
