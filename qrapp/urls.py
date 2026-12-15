from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health_check, name="health_check"),
    path("", views.home, name="home"),
    path("preview/", views.preview, name="preview"),
    path("archive/", views.archive, name="archive"),
    path("media/<str:name>", views.legacy_file),
    path("files/<uuid:pk>/", views.attachment, name="attachment"),
    path("images/<uuid:pk>.png", views.image, name="image"),
    path("delete/<uuid:pk>/", views.delete, name="delete"),
]
