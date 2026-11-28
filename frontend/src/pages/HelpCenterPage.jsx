import {
  ArrowLeft,
  BookOpen,
  ChevronDown,
  ChevronUp,
  FileCheck2,
  FileText,
  FolderOpen,
  LifeBuoy,
  MessageSquare,
  Rocket,
  Search,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';

const HELP_SECTIONS = [
  {
    id: 'getting-started',
    title: '1. Getting Started',
    icon: Rocket,
    description: 'Sign in, upload your first PDF, and understand document statuses.',
    items: [
      {
        id: 'gs-signin',
        title: 'How to sign in',
        body: 'Enter your account username and password on the sign-in screen. Your session remains active while your browser tab or window is open, and you can sign out anytime from the bottom of the left sidebar.',
      },
      {
        id: 'gs-upload',
        title: 'How to upload a PDF',
        body: 'Click the "Upload PDF" button in the left sidebar and select a .pdf file up to 10 MB. Upload progress is shown directly on the button while your document is transferred and processed.',
      },
      {
        id: 'gs-after-upload',
        title: 'What happens after uploading',
        body: 'Once uploaded, DocuMind AI extracts text page by page, splits it into overlapping semantic passages, generates vector embeddings, and indexes them so you can ask questions immediately.',
      },
      {
        id: 'gs-statuses',
        title: 'Understanding document processing statuses',
        body: 'Documents show a status badge in the sidebar: "Processing" means text extraction and indexing are in progress; "Ready" means the document is indexed and searchable; "Failed" means the file could not be processed (for example, if it is corrupted).',
      },
    ],
  },
  {
    id: 'asking-questions',
    title: '2. Asking Questions',
    icon: MessageSquare,
    description: 'Target specific PDFs or search your entire library with streaming answers.',
    items: [
      {
        id: 'aq-single',
        title: 'How to ask questions about a selected document',
        body: 'Click any PDF in the left sidebar to scope your chat to that document. The top bar updates to show the active document title, and every question will only search passages from that file.',
      },
      {
        id: 'aq-all',
        title: 'How to search across all uploaded documents',
        body: 'Select "All Documents" at the top of the sidebar to query across every ready PDF in your account at once. Citations below the answer will tell you which document each passage came from.',
      },
      {
        id: 'aq-effective',
        title: 'How to write effective questions',
        body: 'Be specific about the topic, clause, metric, or section you are looking for (for example, "What is the notice period for termination?" rather than "Tell me about this"). Pressing Enter sends your question; Shift + Enter adds a new line.',
      },
      {
        id: 'aq-streaming',
        title: 'How streaming answers work',
        body: 'Answers stream progressively into the chat as they are generated, so you can start reading immediately without waiting for the entire response to finish. Source citations appear right below the answer once generation completes.',
      },
    ],
  },
  {
    id: 'sources-citations',
    title: '3. Sources and Citations',
    icon: BookOpen,
    description: 'Verify every AI answer against exact document pages and excerpts.',
    items: [
      {
        id: 'sc-meaning',
        title: 'What citations represent',
        body: 'Each citation corresponds to a retrieved passage from your uploaded PDFs that was provided as context to generate the answer. DocuMind AI is instructed to answer only from these retrieved passages.',
      },
      {
        id: 'sc-expand',
        title: 'How to expand a citation',
        body: 'Click any citation card below an AI answer to expand or collapse the full source excerpt. Collapsed cards show a two-line preview along with the document title and page number.',
      },
      {
        id: 'sc-verify',
        title: 'How page numbers and source text help verify answers',
        body: 'Every citation displays the document title, the 1-based PDF page number, and the exact extracted text passage so you can jump straight to the right page and confirm the wording.',
      },
      {
        id: 'sc-check',
        title: 'Why answers should be checked against the original document',
        body: 'AI summaries can occasionally miss nuance in complex tables, footnotes, or legal phrasing. Always cross-check critical figures, dates, and obligations against the cited page in your original PDF.',
      },
    ],
  },
  {
    id: 'document-management',
    title: '4. Document Management',
    icon: FolderOpen,
    description: 'Select, switch scope, and permanently remove uploaded PDFs.',
    items: [
      {
        id: 'dm-select',
        title: 'How to select a document',
        body: 'Click a document in the sidebar to focus the chat on it, or click "All Documents" to widen the search scope. On smaller screens, use the menu button in the top-left corner to open the sidebar.',
      },
      {
        id: 'dm-delete',
        title: 'How to delete a document',
        body: 'Click the trash icon to the right of any document in the sidebar. A confirmation dialog will appear so you can review the document title and either Cancel or permanently Delete it.',
      },
      {
        id: 'dm-after-delete',
        title: 'What happens when a document is deleted',
        body: 'Confirming deletion permanently removes the stored PDF file, its extracted page text, and all of its vector embeddings. If that document was selected or cited in the current chat, the view resets cleanly.',
      },
    ],
  },
  {
    id: 'supported-documents',
    title: '5. Supported Documents',
    icon: FileCheck2,
    description: 'File format, size limits, and PDF text readability requirements.',
    items: [
      {
        id: 'sd-text-pdfs',
        title: 'Text-based PDFs are supported',
        body: 'DocuMind AI supports standard text-based PDFs (.pdf) where text can be selected and copied. Multi-page documents are extracted page by page with page numbers preserved for citations.',
      },
      {
        id: 'sd-ocr',
        title: 'Scanned or image-only PDFs (no OCR yet)',
        body: 'Scanned documents or image-only PDFs may finish processing without readable text because Optical Character Recognition (OCR) is not currently implemented. If a PDF is a scan, run OCR on it before uploading.',
      },
      {
        id: 'sd-limit',
        title: '10 MB upload limit',
        body: 'Each uploaded PDF must be non-empty and no larger than 10 MB. Larger documents should be split into smaller PDFs or compressed before uploading.',
      },
    ],
  },
  {
    id: 'troubleshooting',
    title: '6. Troubleshooting',
    icon: LifeBuoy,
    description: 'Resolve upload, readability, service availability, and streaming issues.',
    items: [
      {
        id: 'tr-upload-fail',
        title: 'PDF upload failures',
        body: 'Ensure the file has a .pdf extension, is not empty, and is under 10 MB. If the document uploads but shows a "Failed" status, the PDF may be encrypted, password-protected, or corrupted.',
      },
      {
        id: 'tr-no-text',
        title: 'Documents that finish processing but contain no readable text',
        body: 'When a PDF is Ready but queries return no relevant information, it is usually a scanned or image-only PDF with no embedded text layer. Convert it with an OCR tool and re-upload.',
      },
      {
        id: 'tr-unavailable',
        title: 'AI service temporarily unavailable',
        body: 'During traffic spikes, the AI provider may return a temporary unavailability error. When this happens, your question is preserved in the chat input and a "Retry question" button appears on the error message.',
      },
      {
        id: 'tr-quota',
        title: 'Rate limits and quota errors',
        body: 'If you see a rate-limit or quota-exceeded message, wait briefly before sending another request rather than retrying immediately in rapid succession.',
      },
      {
        id: 'tr-incomplete',
        title: 'Missing or incomplete answers',
        body: 'If the AI states that the answer is not supported by your documents, check that the right document (or "All Documents") is selected, that the PDF is marked "Ready", and try phrasing your question with keywords from the document.',
      },
      {
        id: 'tr-streaming',
        title: 'Streaming interruptions',
        body: 'If a connection drops mid-stream, an error notice is shown below the partial response. You can use the Retry button or resend your question once your network connection stabilizes.',
      },
    ],
  },
];

export default function HelpCenterPage() {
  const [query, setQuery] = useState('');
  const [openItems, setOpenItems] = useState(() => ({
    'gs-signin': true,
    'gs-upload': true,
  }));

  const normalizedQuery = query.trim().toLowerCase();

  const filteredSections = useMemo(() => {
    if (!normalizedQuery) return HELP_SECTIONS;

    return HELP_SECTIONS.map((section) => {
      const sectionMatches =
        section.title.toLowerCase().includes(normalizedQuery) ||
        section.description.toLowerCase().includes(normalizedQuery);

      const matchingItems = sectionMatches
        ? section.items
        : section.items.filter(
            (item) =>
              item.title.toLowerCase().includes(normalizedQuery) ||
              item.body.toLowerCase().includes(normalizedQuery),
          );

      return { ...section, items: matchingItems };
    }).filter((section) => section.items.length > 0);
  }, [normalizedQuery]);

  const toggleItem = (id) => {
    setOpenItems((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Top navigation bar */}
      <header className="sticky top-0 z-20 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur-sm">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-9 w-9 rounded-xl bg-indigo-600/20 border border-indigo-500/30 flex items-center justify-center text-indigo-400 shrink-0">
              <FileText className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h1 className="text-sm sm:text-base font-semibold text-white truncate">
                DocuMind AI Help Center
              </h1>
              <p className="text-[11px] text-slate-400 truncate">
                Guides, supported formats, and troubleshooting
              </p>
            </div>
          </div>

          <Link
            to="/"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3.5 py-2 text-xs sm:text-sm font-medium text-slate-200 hover:text-white transition-colors shrink-0"
          >
            <ArrowLeft className="h-4 w-4 text-indigo-400" />
            Back to Workspace
          </Link>
        </div>
      </header>

      {/* Main content */}
      <main className="flex-1 max-w-5xl w-full mx-auto px-4 sm:px-6 py-8 space-y-8">
        {/* Search header */}
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 sm:p-8">
          <h2 className="text-xl sm:text-2xl font-semibold text-white tracking-tight">
            How can we help?
          </h2>
          <p className="mt-1.5 text-sm text-slate-400 max-w-2xl">
            Search topics on uploading PDFs, asking questions, reviewing citations, and resolving common issues.
          </p>

          <div className="mt-5 relative max-w-xl">
            <Search className="h-4 w-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search help topics (e.g., citations, OCR, 10 MB, retry)..."
              aria-label="Search help topics"
              className="w-full rounded-xl border border-slate-700 bg-slate-950 pl-10 pr-4 py-2.5 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            />
          </div>
        </section>

        {/* Help sections */}
        {filteredSections.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center">
            <p className="text-sm font-medium text-slate-300">
              No help topics matched "{query}".
            </p>
            <button
              type="button"
              onClick={() => setQuery('')}
              className="mt-3 inline-flex items-center rounded-xl border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3.5 py-1.5 text-xs font-medium text-white transition-colors cursor-pointer"
            >
              Clear search
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6">
            {filteredSections.map((section) => {
              const Icon = section.icon;
              return (
                <section
                  key={section.id}
                  className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 sm:p-6 space-y-4"
                >
                  <div className="flex items-start gap-3">
                    <div className="h-9 w-9 shrink-0 rounded-xl bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400">
                      <Icon className="h-4 w-4" />
                    </div>
                    <div>
                      <h3 className="text-base font-semibold text-white">
                        {section.title}
                      </h3>
                      <p className="text-xs text-slate-400 mt-0.5">
                        {section.description}
                      </p>
                    </div>
                  </div>

                  <div className="space-y-2">
                    {section.items.map((item) => {
                      const isExpanded = Boolean(normalizedQuery) || Boolean(openItems[item.id]);
                      return (
                        <div
                          key={item.id}
                          className="rounded-xl border border-slate-800 bg-slate-950/70 overflow-hidden"
                        >
                          <button
                            type="button"
                            onClick={() => toggleItem(item.id)}
                            aria-expanded={isExpanded}
                            className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left text-sm font-medium text-slate-200 hover:text-white hover:bg-slate-900/60 transition-colors cursor-pointer"
                          >
                            <span>{item.title}</span>
                            {isExpanded ? (
                              <ChevronUp className="h-4 w-4 shrink-0 text-slate-400" />
                            ) : (
                              <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
                            )}
                          </button>
                          {isExpanded && (
                            <div className="px-4 pb-3.5 pt-1 text-sm text-slate-300 leading-relaxed border-t border-slate-800/70">
                              {item.body}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </main>
    </div>
  );
}
