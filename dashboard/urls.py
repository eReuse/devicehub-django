from django.urls import path
from dashboard import views

app_name = 'dashboard'

urlpatterns = [
    path("", views.UnassignedDevicesView.as_view(), name="unassigned"),
    path("all", views.AllDevicesView.as_view(), name="all_device"),
    path("<int:pk>/", views.LotDashboardView.as_view(), name="lot"),
    path("state/<int:pk>/", views.StateDevicesView.as_view(), name="state"),
    path("search", views.SearchView.as_view(), name="search"),
    path("overview", views.InventoryOverviewView.as_view(), name="overview"),
    path('autocomplete/<str:field>/', views.AutocompleteFilterView.as_view(), name='autocomplete'),

]
