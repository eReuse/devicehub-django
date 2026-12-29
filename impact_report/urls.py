from django.urls import path

from impact_report import views

app_name = "impact_report"

urlpatterns = [
    path("lot/<int:pk>/", views.LotReportView.as_view(), name="lot"),
    path("lot/<int:pk>/report/", views.LotReportPageView.as_view(), name="view"),
    path("shared/<int:pk>/<slug:token>/", views.SharedReportView.as_view(), name="shared"),
]
