import {
  FileText,
  Layers,
  Loader2,
  Menu,
  Send,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import MessageBubble from './MessageBubble';

const STARTER_PROMPTS = [
  'Summarize the key takeaways from this document.',
  'What obligations, deadlines, or action items are mentioned?',
  'List the main figures or metrics cited in the text.',
];

export default function ChatArea({
  selectedDocument,
  hasDocuments,
  messages,
  isAsking,
  draftQuestion,
  onSendMessage,
  onClearChat,
  onOpenSidebar,
}) {
  const [input, setInput] = useState('');
  const bottomRef = useRef(null);

  useEffect(() => {
    if (draftQuestion) {
      setInput(draftQuestion);
    }
  }, [draftQuestion]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isAsking]);

  const submitQuestion = () => {
    const trimmed = input.trim();
    if (!trimmed || isAsking) return;
    setInput('');
    onSendMessage(trimmed);
  };

  const handleKeyDown = (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submitQuestion();
    }
  };

  return (
    <div className="flex-1 flex flex-col min-w-0 bg-slate-950">
      {/* Top bar */}
      <header className="h-16 shrink-0 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur-sm px-4 lg:px-6 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={onOpenSidebar}
            className="lg:hidden rounded-lg p-2 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
            aria-label="Open sidebar"
          >
            <Menu className="h-5 w-5" />
          </button>

          <div className="flex items-center gap-2 min-w-0">
            {selectedDocument ? (
              <FileText className="h-4 w-4 shrink-0 text-indigo-400" />
            ) : (
              <Layers className="h-4 w-4 shrink-0 text-indigo-400" />
            )}
            <div className="min-w-0">
              <h2 className="text-sm font-semibold text-white truncate">
                {selectedDocument
                  ? selectedDocument.title
                  : 'All Uploaded Documents'}
              </h2>
              <p className="text-[11px] text-slate-400 truncate">
                {selectedDocument
                  ? 'Scoped to selected PDF'
                  : 'Searching across your entire document library'}
              </p>
            </div>
          </div>
        </div>

        {messages.length > 0 && (
          <button
            type="button"
            onClick={onClearChat}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-300 hover:text-white transition-colors cursor-pointer"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear chat
          </button>
        )}
      </header>

      {/* Message stream / Welcome screen */}
      <main className="flex-1 overflow-y-auto px-4 lg:px-8 py-6">
        {messages.length === 0 ? (
          <div className="h-full max-w-2xl mx-auto flex flex-col items-center justify-center text-center py-8">
            <div className="h-14 w-14 rounded-2xl bg-indigo-600/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400 mb-5">
              <Sparkles className="h-7 w-7" />
            </div>
            <h3 className="text-2xl font-semibold text-white tracking-tight mb-2">
              Ask questions grounded in your PDFs
            </h3>
            <p className="text-sm text-slate-400 max-w-lg mb-8 leading-relaxed">
              {hasDocuments
                ? 'Ask a question below to retrieve the most relevant passages and get cited answers from Gemini.'
                : 'Upload a PDF in the left sidebar to extract, chunk, and index it into ChromaDB, then ask questions here.'}
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 w-full text-left">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => setInput(prompt)}
                  className="rounded-xl border border-slate-800 bg-slate-900/70 hover:border-indigo-500/40 hover:bg-slate-900 p-3.5 text-xs text-slate-300 leading-relaxed transition-colors cursor-pointer"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="max-w-3xl mx-auto space-y-6">
            {messages.map((msg) => (
              <MessageBubble
                key={msg.id}
                message={msg}
                onRetry={(q) => {
                  if (!isAsking) {
                    setInput('');
                    onSendMessage(q);
                  }
                }}
              />
            ))}

            {isAsking && (
              <div className="flex items-center gap-3 text-sm text-slate-400 pl-1">
                <div className="h-8 w-8 rounded-full bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-300">
                  <Loader2 className="h-4 w-4 animate-spin" />
                </div>
                <span>Searching documents and generating grounded answer...</span>
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        )}
      </main>

      {/* Input composer */}
      <footer className="shrink-0 border-t border-slate-800/90 bg-slate-950 px-4 lg:px-8 py-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submitQuestion();
          }}
          className="max-w-3xl mx-auto"
        >
          <div className="flex items-end gap-2 rounded-2xl border border-slate-800 bg-slate-900/90 p-2 focus-within:border-indigo-500/60 focus-within:ring-1 focus-within:ring-indigo-500/40">
            <textarea
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isAsking}
              placeholder={
                selectedDocument
                  ? `Ask about "${selectedDocument.title}"...`
                  : 'Ask a question across your uploaded documents...'
              }
              className="flex-1 resize-none bg-transparent px-3 py-2 text-sm text-white placeholder-slate-500 focus:outline-none max-h-36"
            />
            <button
              type="submit"
              disabled={isAsking || !input.trim()}
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 disabled:cursor-not-allowed text-white transition-colors cursor-pointer"
              aria-label="Send question"
            >
              {isAsking ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
            </button>
          </div>
          <p className="mt-2 text-[11px] text-slate-500 text-center">
            Press Enter to send · Shift + Enter for a new line
          </p>
        </form>
      </footer>
    </div>
  );
}
