from pathlib import Path

from rest_framework import serializers

from .models import Document

MAX_PDF_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_PDF_CONTENT_TYPES = {
    'application/pdf',
    'application/x-pdf',
    'application/octet-stream',
}


class DocumentUploadSerializer(serializers.ModelSerializer):
    """Validates and creates uploaded PDF Document records."""

    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    file = serializers.FileField(write_only=True)

    class Meta:
        model = Document
        fields = ('id', 'title', 'file', 'file_size', 'status', 'uploaded_at')
        read_only_fields = ('id', 'file_size', 'status', 'uploaded_at')

    def validate_file(self, uploaded_file):
        if uploaded_file.size == 0:
            raise serializers.ValidationError('Uploaded file cannot be empty.')

        if uploaded_file.size > MAX_PDF_SIZE_BYTES:
            raise serializers.ValidationError('File size must not exceed 10 MB.')

        if Path(uploaded_file.name).suffix.lower() != '.pdf':
            raise serializers.ValidationError('Only PDF files are allowed.')

        content_type = getattr(uploaded_file, 'content_type', None)
        if content_type and content_type.lower() not in ALLOWED_PDF_CONTENT_TYPES:
            raise serializers.ValidationError('Invalid content type. Only PDF files are allowed.')

        header = uploaded_file.read(5)
        uploaded_file.seek(0)
        if header != b'%PDF-':
            raise serializers.ValidationError('Uploaded file is not a valid PDF document.')

        return uploaded_file

    def create(self, validated_data):
        uploaded_file = validated_data['file']
        title = (validated_data.get('title') or '').strip()

        if not title:
            title = Path(uploaded_file.name).stem or uploaded_file.name

        validated_data['title'] = title[:255]
        validated_data['file_size'] = uploaded_file.size
        return super().create(validated_data)


class ChatAskSerializer(serializers.Serializer):
    """Validates RAG question-answering requests."""

    question = serializers.CharField(allow_blank=False, trim_whitespace=True)
    document_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def validate_question(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError('Question cannot be blank.')
        return cleaned
