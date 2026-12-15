from django.urls import path

from . import research_views as views
from .calendar_views import calendar_view

app_name = "research"
urlpatterns = [
    path("", views.tree, name="index"),
    path("calendar/", calendar_view, name="calendar"),
    path("new/", views.ask, name="ask"),
    path("<uuid:pk>/", views.tree, name="detail"),
]
