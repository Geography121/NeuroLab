from django.urls import path

from . import link_views

app_name = "links"
urlpatterns = [
    path("confirm/", link_views.confirm, name="confirm"),
    path("save/", link_views.save, name="save"),
]
