import { CheckCircle2, X } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  askQuestionStream,
  deleteDocument,
  extractApiError,
  isRetryableError,
  uploadDocument,
} from '../api/client';
import ChatArea from '../components/ChatArea';
import ConfirmDeleteModal from '../components/ConfirmDeleteModal';
import Sidebar from '../components/Sidebar';
import { useAuth } from '../context/AuthContext';

function getSessionDocsKey(username) {
  return `documind_docs_${username}`;
}

export default function WorkspacePage() {
  const { username, logout } = useAuth();

  const [documents, setDocuments] = useState(() => {
    try {
      const raw = sessionStorage.getItem(getSessionDocsKey(username));
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  });
  const [selectedDocumentId, setSelectedDocumentId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [draftQuestion, setDraftQuestion] = useState('');
  const [isAsking, setIsAsking] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadError, setUploadError] = useState('');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [documentToDelete, setDocumentToDelete] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const [notification, setNotification] = useState('');
  const streamAbortRef = useRef(null);

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    try {
      sessionStorage.setItem(
        getSessionDocsKey(username),
        JSON.stringify(documents),
      );
    } catch {
      // Ignore storage quota errors
    }
  }, [documents, username]);

  const selectedDocument = useMemo(
    () => documents.find((doc) => doc.id === selectedDocumentId) || null,
    [documents, selectedDocumentId],
  );

  const handleUploadFile = useCallback(async (file, validationError) => {
    if (validationError || !file) {
      setUploadError(validationError || 'Invalid file.');
      return;
    }

    setUploadError('');
    setIsUploading(true);
    setUploadProgress(0);

    try {
      const created = await uploadDocument({
        file,
        onUploadProgress: (evt) => {
          if (evt.total) {
            setUploadProgress(Math.round((evt.loaded * 100) / evt.total));
          }
        },
      });

      setDocuments((prev) => [created, ...prev.filter((d) => d.id !== created.id)]);

      if (created.status === 'FAILED') {
        setUploadError(
          `"${created.title}" was uploaded, but PDF ingestion failed on the server.`,
        );
      } else {
        setSelectedDocumentId(created.id);
      }
    } catch (error) {
      setUploadError(extractApiError(error));
    } finally {
      setIsUploading(false);
      setUploadProgress(0);
    }
  }, []);

  const handleConfirmDelete = useCallback(
    async (doc) => {
      if (!doc || isDeleting) return;
      setDeleteError('');
      setIsDeleting(true);

      try {
        await deleteDocument(doc.id);

        setDocuments((prev) => prev.filter((item) => item.id !== doc.id));

        const wasSelected = selectedDocumentId === doc.id;
        if (wasSelected) {
          setSelectedDocumentId(null);
        }

        setMessages((prev) => {
          if (wasSelected) return [];
          const referencesDeleted = prev.some(
            (msg) =>
              Array.isArray(msg.citations) &&
              msg.citations.some((c) => c.document_id === doc.id),
          );
          return referencesDeleted ? [] : prev;
        });

        setDocumentToDelete(null);
        setNotification(`Deleted "${doc.title}" permanently.`);
      } catch (error) {
        setDeleteError(extractApiError(error));
      } finally {
        setIsDeleting(false);
      }
    },
    [isDeleting, selectedDocumentId],
  );

  const handleSendMessage = useCallback(
    async (question) => {
      streamAbortRef.current?.abort();
      const controller = new AbortController();
      streamAbortRef.current = controller;

      setDraftQuestion('');
      const timestamp = Date.now();
      const userMessage = {
        id: `user-${timestamp}`,
        role: 'user',
        content: question,
      };
      const aiMessageId = `ai-${timestamp}`;
      let aiBubbleAdded = false;

      setMessages((prev) => [...prev, userMessage]);
      setIsAsking(true);

      try {
        await askQuestionStream({
          question,
          documentId: selectedDocumentId,
          signal: controller.signal,
          onToken: (chunk) => {
            if (!aiBubbleAdded) {
              aiBubbleAdded = true;
              setIsAsking(false);
              setMessages((prev) => [
                ...prev,
                {
                  id: aiMessageId,
                  role: 'assistant',
                  content: chunk,
                  citations: [],
                },
              ]);
            } else {
              setMessages((prev) =>
                prev.map((msg) =>
                  msg.id === aiMessageId
                    ? { ...msg, content: msg.content + chunk }
                    : msg,
                ),
              );
            }
          },
          onCitations: (citations) => {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === aiMessageId ? { ...msg, citations } : msg,
              ),
            );
          },
        });
      } catch (error) {
        if (error?.name === 'AbortError') return;
        const retryable = isRetryableError(error);
        if (retryable) {
          setDraftQuestion(question);
        }
        setMessages((prev) => [
          ...prev,
          {
            id: `err-${Date.now()}`,
            role: 'error',
            content: retryable
              ? 'The AI service is temporarily experiencing high demand. Your question has been preserved below—please try again in a moment.'
              : extractApiError(error),
            retryable,
            questionToRetry: retryable ? question : null,
          },
        ]);
      } finally {
        setIsAsking(false);
        if (streamAbortRef.current === controller) {
          streamAbortRef.current = null;
        }
      }
    },
    [selectedDocumentId],
  );

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-slate-950 text-slate-100">
      <Sidebar
        username={username}
        documents={documents}
        selectedDocumentId={selectedDocumentId}
        onSelectDocument={setSelectedDocumentId}
        onUploadFile={handleUploadFile}
        onRequestDelete={(doc) => {
          setDeleteError('');
          setDocumentToDelete(doc);
        }}
        isUploading={isUploading}
        uploadProgress={uploadProgress}
        uploadError={uploadError}
        onClearUploadError={() => setUploadError('')}
        onLogout={logout}
        isOpen={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
      />

      <ChatArea
        selectedDocument={selectedDocument}
        hasDocuments={documents.length > 0}
        messages={messages}
        isAsking={isAsking}
        draftQuestion={draftQuestion}
        onSendMessage={handleSendMessage}
        onClearChat={() => setMessages([])}
        onOpenSidebar={() => setSidebarOpen(true)}
      />

      <ConfirmDeleteModal
        document={documentToDelete}
        isDeleting={isDeleting}
        error={deleteError}
        onCancel={() => {
          if (!isDeleting) {
            setDeleteError('');
            setDocumentToDelete(null);
          }
        }}
        onConfirm={handleConfirmDelete}
      />

      {notification && (
        <div
          role="status"
          className="fixed bottom-5 right-5 z-50 flex items-center gap-2.5 rounded-xl border border-emerald-500/40 bg-slate-900/95 px-4 py-3 text-sm text-emerald-200 shadow-2xl"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
          <span>{notification}</span>
          <button
            type="button"
            onClick={() => setNotification('')}
            className="ml-1 text-slate-400 hover:text-white cursor-pointer"
            aria-label="Dismiss notification"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  );
}
