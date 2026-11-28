import { BookOpen, ChevronDown, ChevronUp, FileText } from 'lucide-react';
import { useState } from 'react';

export default function CitationCard({ citation, index }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="rounded-xl border border-slate-700/80 bg-slate-900/70 p-3 text-xs transition-colors hover:border-slate-600">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="w-full flex items-center justify-between gap-2 text-left cursor-pointer"
      >
        <div className="flex items-center gap-2 min-w-0">
          <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-indigo-500/15 text-[11px] font-semibold text-indigo-300">
            {index + 1}
          </span>
          <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          <span className="font-medium text-slate-200 truncate">
            {citation.document_title}
          </span>
          <span className="shrink-0 rounded-full bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300 border border-slate-700">
            Page {citation.page_number}
          </span>
        </div>
        <span className="shrink-0 text-slate-400">
          {expanded ? (
            <ChevronUp className="h-4 w-4" />
          ) : (
            <ChevronDown className="h-4 w-4" />
          )}
        </span>
      </button>

      <div
        className={`mt-2 text-slate-300/90 leading-relaxed border-t border-slate-800 pt-2 ${
          expanded ? '' : 'line-clamp-2'
        }`}
      >
        <BookOpen className="h-3 w-3 inline mr-1.5 text-indigo-400 align-text-top" />
        {citation.text}
      </div>
    </div>
  );
}
