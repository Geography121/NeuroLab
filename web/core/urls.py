from django.urls import include, path

from . import views, lab_service, studio_service, course_views, compare_views

urlpatterns = [
    path("research/", include("core.research_urls")),
    path("journal/", include("core.journal_urls")),
    path("activity/", include("core.activity_urls")),
    path("links/", include("core.link_urls")),
    path("", views.home, name="home"),
    path("courses/", course_views.courses, name="courses"),
    path("atlas/", views.atlas, name="atlas"),
    path("lab/scope/", views.scope, name="scope"),
    path("lab/grid/", views.lif_grid, name="lif_grid"),
    path("notes/", views.notes_list, name="notes_list"),
    path("notes/<int:pk>/", views.note_detail, name="note_detail"),
    path("papers/", views.papers_list, name="papers_list"),
    path("papers/sync/", views.papers_sync, name="papers_sync"),
    path("papers/<str:item_key>/", views.paper_detail, name="paper_detail"),
    path("lab/", views.lab_index, name="lab_index"),
    path("lab/compare/", compare_views.compare, name="compare"),
    path("lab/standard/", lab_service.control, name="lab_control"),
    path("lab/personal/", studio_service.control, name="studio_control"),
    path("lab/trial/<str:run_id>/", views.lab_run_detail, {"trial": True}, name="trial_detail"),
    path("lab/trial/<str:run_id>/files/<str:file_name>", views.lab_run_file,
         {"trial": True}, name="trial_file"),
    path("lab/runs/<str:run_id>/", views.lab_run_detail, name="lab_run_detail"),
    path(
        "lab/runs/<str:run_id>/files/<str:file_name>",
        views.lab_run_file,
        name="lab_run_file",
    ),
]
