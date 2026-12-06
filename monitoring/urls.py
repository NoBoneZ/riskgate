from django.urls import path

from monitoring import views

urlpatterns = [
    path("health", views.health),
    path("v1/sandbox/keys", views.SandboxKeyView.as_view()),
    path("v1/rules", views.RuleListView.as_view()),
    path("v1/rules/<str:code>", views.RuleDetailView.as_view()),
    path("v1/blocklist", views.BlocklistView.as_view()),
    path("v1/blocklist/<str:account_number>", views.BlocklistEntryView.as_view()),
    path("v1/transactions", views.TransactionCreateView.as_view()),
    path("v1/transactions/<uuid:pk>", views.TransactionDetailView.as_view()),
    path("v1/usage", views.UsageView.as_view()),
]
