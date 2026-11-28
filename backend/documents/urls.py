from django.urls import path

from .views import DocumentDeleteView, DocumentUploadView

app_name = 'documents'

urlpatterns = [
    path('upload/', DocumentUploadView.as_view(), name='upload'),
    path('<int:document_id>/', DocumentDeleteView.as_view(), name='delete'),
]
