from django.urls import path
from django.views.generic import RedirectView
from device import views

app_name = 'product'

urlpatterns = [
    # Former address of the web form, now under Evidences (evidence:form).
    path("add/", RedirectView.as_view(
        pattern_name="evidence:form", permanent=True, query_string=True)),
    # path("edit/<str:pk>/", views.EditDeviceView.as_view(), name="edit"),
    path("<str:pk>/", views.DetailsView.as_view(), name="details"),
    path("<str:pk>/dpp/", views.ProductDPPView.as_view(), name="dpp"),
    path("<str:pk>/user_property/add",
         views.AddUserPropertyView.as_view(), name="add_user_property"),
    path("<str:device_id>/user_property/<int:pk>/delete",
         views.DeleteUserPropertyView.as_view(), name="delete_user_property"),
    path("<str:device_id>/user_property/<int:pk>/update",
         views.UpdateUserPropertyView.as_view(), name="update_user_property"),
    path("<str:pk>/public/", views.PublicDeviceWebView.as_view(), name="device_web"),
    path("<str:device_id>/issue-dpp/", views.IssueDigitalPassportView.as_view(), name="issue_dpp"),
    path('<str:pk>/label/print', views.DeviceBulkLabelView.as_view(), name='single_label'),
    path('labels/print', views.DeviceBulkLabelView.as_view(), name='bulk_labels'),
]
