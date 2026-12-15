from django.urls import path

from .activity_views import record

app_name = "activity"
urlpatterns = [path("", record, name="record")]
