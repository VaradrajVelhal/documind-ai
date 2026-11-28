import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileText,
  HelpCircle,
  Layers,
  Loader2,
  LogOut,
  Trash2,
  Upload,
  X,
  XCircle,
} from 'lucide-react';
import { useRef } from 'react';
import { Link } from 'react-router-dom';

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024;

function formatBytes(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function StatusBadge({ status }) {
  if (status === 'COMPLETED') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-medium text-emerald-400">
        <CheckCircle2 className="h-3 w-3" />
        Ready
      </span>
    );
  }
  if (status === 'FAILED') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-medium text-rose-400">
        <XCircle className="h-3 w-3" />
        Failed
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-[10px] font-medium text-amber-400">
      <Clock className="h-3 w-3" />
      Processing
    </span>
  );
}

export default function Sidebar({
  username,
  documents,
  selectedDocumentId,
  onSelectDocument,
  onUploadFile,
  onRequestDelete,
  isUploading,
  uploadProgress,
  uploadError,
  onClearUploadError,
  onLogout,
  isOpen,
  onClose,
}) {
  const fileInputRef = useRef(null);

  const handleFileChange = (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;

    if (!file.name.toLowerCase().endsWith('.pdf')) {
      onUploadFile(null, 'Only PDF files (.pdf) are supported.');
      return;
    }
    if (file.size === 0) {
      onUploadFile(null, 'The selected PDF file is empty.');
      return;
    }
    if (file.size > MAX_FILE_SIZE_BYTES) {
      onUploadFile(null, 'File size exceeds the 10 MB limit.');
      return;
    }

    onUploadFile(file, null);
  };

  return (
    <>
      {isOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/60 backdrop-blur-xs lg:hidden"
          onClick={onClose}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 w-76 flex flex-col border-r border-slate-800 bg-slate-900 transition-transform duration-200 lg:static lg:translate-x-0 ${
          isOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        {/* Brand header */}
        <div className="flex items-center justify-between px-4 py-4 border-b border-slate-800">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-indigo-600/20 border border-indigo-500/30 flex items-center justify-center text-indigo-400">
              <FileText className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-sm font-semibold text-white tracking-tight">
                DocuMind AI
              </h1>
              <p className="text-[11px] text-slate-400">Document Intelligence</p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="lg:hidden rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
            aria-label="Close sidebar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Upload action */}
        <div className="p-4 border-b border-slate-800/80 space-y-3">
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,application/pdf"
            className="hidden"
            onChange={handleFileChange}
          />
          <button
            type="button"
            disabled={isUploading}
            onClick={() => fileInputRef.current?.click()}
            className="w-full flex items-center justify-center gap-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-60 disabled:cursor-not-allowed px-4 py-2.5 text-sm font-medium text-white transition-colors cursor-pointer shadow-sm"
          >
            {isUploading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Uploading {uploadProgress > 0 ? `${uploadProgress}%` : '...'}
              </>
            ) : (
              <>
                <Upload className="h-4 w-4" />
                Upload PDF
              </>
            )}
          </button>

          {uploadError && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200 flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400 mt-0.5" />
              <span className="flex-1 leading-relaxed">{uploadError}</span>
              <button
                type="button"
                onClick={onClearUploadError}
                className="text-rose-300 hover:text-white cursor-pointer"
                aria-label="Dismiss error"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>

        {/* Document list */}
        <div className="flex-1 overflow-y-auto p-3 space-y-1.5">
          <p className="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Search Scope
          </p>

          <button
            type="button"
            onClick={() => {
              onSelectDocument(null);
              onClose();
            }}
            className={`w-full flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm transition-colors cursor-pointer ${
              selectedDocumentId === null
                ? 'bg-indigo-600/20 text-indigo-200 border border-indigo-500/40'
                : 'text-slate-300 hover:bg-slate-800/70 border border-transparent'
            }`}
          >
            <Layers className="h-4 w-4 shrink-0 text-indigo-400" />
            <div className="min-w-0 flex-1">
              <div className="font-medium truncate">All Documents</div>
              <div className="text-[11px] text-slate-400">
                Query across your library
              </div>
            </div>
          </button>

          <p className="px-2 pt-3 pb-1 text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Uploaded PDFs ({documents.length})
          </p>

          {documents.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-800 px-3 py-6 text-center text-xs text-slate-500">
              No PDFs uploaded in this session yet.
            </div>
          ) : (
            documents.map((doc) => {
              const isSelected = selectedDocumentId === doc.id;
              return (
                <div
                  key={doc.id}
                  className={`group flex items-start gap-2 rounded-xl px-3 py-2.5 transition-colors ${
                    isSelected
                      ? 'bg-indigo-600/20 text-white border border-indigo-500/40'
                      : 'text-slate-300 hover:bg-slate-800/70 border border-transparent'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => {
                      onSelectDocument(doc.id);
                      onClose();
                    }}
                    className="flex flex-1 items-start gap-2.5 min-w-0 text-left cursor-pointer"
                  >
                    <FileText className="h-4 w-4 shrink-0 mt-0.5 text-slate-400" />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium truncate">
                        {doc.title}
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-slate-400">
                        <span>{formatBytes(doc.file_size)}</span>
                        <StatusBadge status={doc.status} />
                      </div>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onRequestDelete(doc);
                    }}
                    className="shrink-0 rounded-lg p-1.5 text-slate-500 hover:bg-rose-500/15 hover:text-rose-400 transition-colors cursor-pointer"
                    aria-label={`Delete ${doc.title}`}
                    title={`Delete ${doc.title}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })
          )}
        </div>

        {/* Help & User footer */}
        <div className="border-t border-slate-800 p-3 space-y-2">
          <Link
            to="/help"
            onClick={onClose}
            className="w-full flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800/80 hover:text-white transition-colors"
          >
            <HelpCircle className="h-4 w-4 text-indigo-400" />
            Help &amp; Guide
          </Link>

          <div className="flex items-center justify-between gap-2 px-1 pt-1">
            <div className="min-w-0">
              <p className="text-xs font-medium text-slate-200 truncate">
                {username}
              </p>
              <p className="text-[11px] text-slate-500">Active session</p>
            </div>
            <button
              type="button"
              onClick={onLogout}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/70 hover:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-300 hover:text-white transition-colors cursor-pointer"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign out
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
