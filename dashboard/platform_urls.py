from django.urls import path
from dashboard import platform_views as views

app_name = "platform"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("docs/", views.docs, name="docs"),
    path("docs/<slug:slug>/", views.docs, name="docs-page"),
    path("backups/", views.backups, name="backups"),
    path("backups/<int:pk>/download/", views.backup_download, name="backup-download"),
    path("audit/", views.audit, name="audit"),
    path("stores/<int:pk>/", views.store_detail, name="store-detail"),
    path("<slug:resource>/", views.resource_list, name="list"),
    path("<slug:resource>/new/", views.resource_edit, name="create"),
    path("<slug:resource>/<int:pk>/edit/", views.resource_edit, name="edit"),
    path("<slug:resource>/<int:pk>/delete/", views.resource_delete, name="delete"),
]
