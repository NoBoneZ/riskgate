from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

public = {"authentication_classes": [], "permission_classes": [], "throttle_classes": []}

urlpatterns = [
    path("", include("monitoring.urls")),
    path("api/schema", SpectacularAPIView.as_view(**public), name="schema"),
    path("api/docs", SpectacularSwaggerView.as_view(url_name="schema", **public)),
]
