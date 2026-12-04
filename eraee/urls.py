from django.urls import path

from eraee import views

app_name = "eraee"

urlpatterns = [
    path("registration/", views.RegistrationView.as_view(), name="registration"),
    path("product-types/", views.DeviceTypeMappingView.as_view(), name="device_types"),
    path("catalog/<str:catalog>/", views.CatalogView.as_view(), name="catalog"),
    path("lot/<int:pk>/", views.LotEraeeView.as_view(), name="lot"),
    path("lot/<int:pk>/donor/", views.DonorDeclarationView.as_view(), name="donor_declaration"),
    path("lot/<int:pk>/donor/<uuid:id>/", views.DonorAnswerView.as_view(), name="donor_answer"),
    path("offer/<uuid:id>/", views.OfferAnswerView.as_view(), name="offer_answer"),
]
