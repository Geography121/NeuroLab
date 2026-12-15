from django.urls import path

from .journal_views import save

app_name = "journal"
urlpatterns = [path("<uuid:pk>/", save, name="save")]
