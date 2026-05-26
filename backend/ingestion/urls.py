from django.urls import path, include
from rest_framework.routers import DefaultRouter
from ingestion.views import RecordViewSet, IngestionUploadView, DashboardMetricsView, SeedDatabaseView

router = DefaultRouter()
router.register(r'records', RecordViewSet, basename='record')

urlpatterns = [
    path('ingest/upload/', IngestionUploadView.as_view(), name='ingest-upload'),
    path('metrics/', DashboardMetricsView.as_view(), name='dashboard-metrics'),
    path('seed/', SeedDatabaseView.as_view(), name='db-seed'),
    path('', include(router.urls)),
]
