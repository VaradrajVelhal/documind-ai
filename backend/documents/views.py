import logging

from django.http import StreamingHttpResponse
from rest_framework import generics, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Document
from .serializers import ChatAskSerializer, DocumentUploadSerializer
from .services.ingestion import process_document
from .services.retrieval import (
    DocumentAccessError,
    RetrievalError,
    ServiceTemporarilyUnavailableError,
    answer_question,
    format_ndjson_event,
    stream_answer_question,
)
from .services.vector_store import VectorStoreError, delete_document_chunks

logger = logging.getLogger(__name__)


class DocumentUploadView(generics.CreateAPIView):
    """Authenticated endpoint for uploading and ingesting PDF documents."""

    serializer_class = DocumentUploadSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def perform_create(self, serializer):
        document = serializer.save(user=self.request.user)
        process_document(document)


class ChatAskView(APIView):
    """Authenticated RAG question-answering endpoint."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChatAskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        question = serializer.validated_data['question']
        document_id = serializer.validated_data.get('document_id')

        try:
            result = answer_question(
                user=request.user,
                question=question,
                document_id=document_id,
            )
        except DocumentAccessError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except ServiceTemporarilyUnavailableError as exc:
            return Response(
                {'detail': str(exc), 'retryable': True},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except RetrievalError as exc:
            return Response(
                {'detail': str(exc), 'retryable': False},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {
                'answer': result.answer,
                'citations': [
                    {
                        'document_id': c.document_id,
                        'document_title': c.document_title,
                        'page_number': c.page_number,
                        'text': c.text,
                    }
                    for c in result.citations
                ],
            },
            status=status.HTTP_200_OK,
        )


class ChatStreamView(APIView):
    """Authenticated streaming RAG question-answering endpoint (NDJSON)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChatAskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        question = serializer.validated_data['question']
        document_id = serializer.validated_data.get('document_id')

        if document_id is not None and not Document.objects.filter(
            id=document_id,
            user=request.user,
        ).exists():
            return Response(
                {'detail': 'Document not found or access denied.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        def event_stream():
            events = stream_answer_question(
                user=request.user,
                question=question,
                document_id=document_id,
            )
            try:
                for event in events:
                    yield format_ndjson_event(event)
            finally:
                if hasattr(events, 'close'):
                    events.close()

        response = StreamingHttpResponse(
            event_stream(),
            content_type='application/x-ndjson',
        )
        response['Cache-Control'] = 'no-cache'
        response['X-Accel-Buffering'] = 'no'
        return response


class DocumentDeleteView(APIView):
    """Authenticated endpoint for permanently deleting an owned Document."""

    permission_classes = [IsAuthenticated]

    def delete(self, request, document_id: int):
        document = Document.objects.filter(id=document_id, user=request.user).first()
        if document is None:
            return Response(
                {'detail': 'Document not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            delete_document_chunks(document.id)
        except VectorStoreError as exc:
            logger.warning('Vector cleanup failed for document %s: %s', document.id, exc)
            return Response(
                {'detail': 'Unable to delete document vectors right now. Please try again.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if document.file and document.file.name:
            try:
                document.file.delete(save=False)
            except Exception as exc:
                logger.exception('Failed to delete PDF file for document %s: %s', document.id, exc)
                return Response(
                    {'detail': 'Unable to delete the stored PDF file. Please try again.'},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

        document.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
