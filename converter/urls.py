from django.urls import path
from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("start/", views.start, name="start"),
    path("status/<str:job_id>/", views.status, name="status"),
    path("download/<str:job_id>/", views.download, name="download"),
]
