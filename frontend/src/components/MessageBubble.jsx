import { AlertCircle, Bot, RotateCcw, User } from 'lucide-react';
import CitationCard from './CitationCard';

function FormattedAnswer({ text }) {
  const blocks = (text || '').split(/\n\n+/);

  return (
    <div className="space-y-2.5 text-sm leading-relaxed text-slate-100">
      {blocks.map((block, idx) => {
        const lines = block.split('\n');
        const isBulletList = lines.every(
          (line) => /^[-*•]\s+/.test(line.trim()) || !line.trim(),
        );

        if (isBulletList) {
          return (
            <ul key={idx} className="list-disc pl-5 space-y-1">
              {lines
                .filter((line) => line.trim())
                .map((line, lineIdx) => (
                  <li key={lineIdx}>{line.trim().replace(/^[-*•]\s+/, '')}</li>
                ))}
            </ul>
          );
        }

        return (
          <p key={idx} className="whitespace-pre-wrap">
            {block}
          </p>
        );
      })}
    </div>
  );
}

export default function MessageBubble({ message, onRetry }) {
  const isUser = message.role === 'user';
  const isError = message.role === 'error';

  if (isUser) {
    return (
      <div className="flex justify-end gap-3">
        <div className="max-w-2xl rounded-2xl rounded-tr-sm bg-indigo-600 px-4 py-3 text-sm text-white shadow-sm">
          <p className="whitespace-pre-wrap leading-relaxed">{message.content}</p>
        </div>
        <div className="h-8 w-8 shrink-0 rounded-full bg-slate-800 border border-slate-700 flex items-center justify-center text-slate-300">
          <User className="h-4 w-4" />
        </div>
      </div>
    );
  }

  if (isError) {
    return (
      <div className="flex justify-start gap-3">
        <div className="h-8 w-8 shrink-0 rounded-full bg-rose-500/15 border border-rose-500/30 flex items-center justify-center text-rose-400">
          <AlertCircle className="h-4 w-4" />
        </div>
        <div className="max-w-2xl rounded-2xl rounded-tl-sm border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200 space-y-2.5">
          <p>{message.content}</p>
          {message.retryable && message.questionToRetry && onRetry && (
            <button
              type="button"
              onClick={() => onRetry(message.questionToRetry)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/40 bg-rose-500/20 hover:bg-rose-500/30 px-3 py-1.5 text-xs font-medium text-rose-100 transition-colors cursor-pointer"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Retry question
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-start gap-3">
      <div className="h-8 w-8 shrink-0 rounded-full bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-300">
        <Bot className="h-4 w-4" />
      </div>
      <div className="max-w-3xl flex-1 space-y-3">
        <div className="rounded-2xl rounded-tl-sm border border-slate-800 bg-slate-900/90 px-4 py-3.5 shadow-sm">
          <FormattedAnswer text={message.content} />
        </div>

        {Array.isArray(message.citations) && message.citations.length > 0 && (
          <div className="space-y-2">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400 px-1">
              Sources ({message.citations.length})
            </p>
            <div className="grid grid-cols-1 gap-2">
              {message.citations.map((citation, idx) => (
                <CitationCard
                  key={`${citation.document_id}-${citation.page_number}-${idx}`}
                  citation={citation}
                  index={idx}
                />
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
