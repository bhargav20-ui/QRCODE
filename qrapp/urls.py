from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("media/<str:name>", views.legacy_file),
    path("files/<uuid:pk>/", views.attachment, name="attachment"),
    path("images/<uuid:pk>.png", views.image, name="image"),
    path("delete/<uuid:pk>/", views.delete, name="delete"),
]
