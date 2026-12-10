# from django.urls import path, include
# from rest_framework.routers import DefaultRouter
# from snapshot.views import SnapshotViewSet

# router = DefaultRouter()
# router.register(r'snapshots', SnapshotViewSet)

# urlpatterns = [
#     path('', include(router.urls)),
# ]
from django.urls import path
from django.views.generic import RedirectView
from device.views import NewDeviceView
from evidence import views

app_name = 'evidence'

urlpatterns = [
    path("", views.ListEvidencesView.as_view(), name="list"),
    # The ways of adding evidence, as in the Evidences menu.
    path("json", views.UploadView.as_view(), name="json"),
    path("spreadsheet", views.ImportView.as_view(), name="spreadsheet"),
    path("photo", views.ImportPhotoView.as_view(), name="photo"),
    path("form", NewDeviceView.as_view(), name="form"),
    # Former addresses, kept so that bookmarks and links still work.
    path("upload", RedirectView.as_view(
        pattern_name="evidence:json", permanent=True, query_string=True)),
    path("import", RedirectView.as_view(
        pattern_name="evidence:spreadsheet", permanent=True, query_string=True)),
    path("<uuid:pk>", views.EvidenceView.as_view(), name="details"),
    path("<uuid:pk>/eraseserver", views.EraseServerView.as_view(), name="erase_server"),
    path("<uuid:pk>/download", views.DownloadEvidenceView.as_view(), name="download"),
    path("<uuid:pk>/photo", views.PhotoEvidenceView.as_view(), name="photo_file"),
    path("alias/<str:pk>/<uuid:snapshot_id>/delete", views.DeleteEvidenceAliasView.as_view(), name="delete_alias"),
    path("tag/<str:pk>/delete", views.DeleteEvidenceAliasView.as_view(), name="delete_tag"),

    path('credential/<uuid:uuid>/', views.CredentialDetailView.as_view(), name='credential_detail'),

]
