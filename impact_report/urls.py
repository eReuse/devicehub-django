from django.urls import path

from impact_report import views

app_name = "impact_report"

urlpatterns = [
    path("lot/<int:pk>/", views.LotReportView.as_view(), name="lot"),
    path("shared/<int:pk>/<slug:token>/", views.SharedReportView.as_view(), name="shared"),
]
