import { useEffect, useState } from 'react';
import { Cpu, Database, Loader2, ScanText } from 'lucide-react';

import { Badge, Card } from './common';
import axiosInstance from '../services/axios';
import { graderLabel } from '../utils/format';

/** Shows which grader / OCR / embedding backends are active and syllabus indexing progress. */
function SystemStatus() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    let timer;
    const load = () => axiosInstance.get('/system/status')
      .then(({ data }) => {
        if (!active) return;
        setStatus(data);
        setError('');
        if (data.syllabusIndexing) timer = setTimeout(load, 3000);
      })
      .catch(() => { if (active) setError('Backend not reachable. Is it running on port 8000?'); });
    load();
    return () => { active = false; clearTimeout(timer); };
  }, []);

  if (error) return <Card><p role="alert" className="text-sm text-rose-700">{error}</p></Card>;
  if (!status) return null;
  const subjects = Object.entries(status.syllabus || {});
  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-slate-900">System Telemetry</h2>
          <p className="text-xs text-slate-500">Vector search backend: <span className="font-mono font-medium text-slate-700">{status.searchBackend || 'n/a'}</span></p>
        </div>
        <Badge variant={status.syllabusIndexing ? 'warning' : 'success'} dot>
          {status.syllabusIndexing ? 'Indexing syllabus…' : 'Pipeline ready'}
        </Badge>
      </div>
      <div className="grid gap-3 text-sm sm:grid-cols-3">
        <div className="flex items-start gap-3 rounded-xl border border-sky-200/80 bg-sky-50/70 p-3.5">
          <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg bg-sky-600 text-white shadow-xs">
            <Cpu className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wider text-sky-700">Active Grader</p>
            <p className="mt-0.5 truncate font-bold text-slate-900">{graderLabel(status.grader.active_grader)}</p>
            {status.grader.llm_error && <p className="mt-0.5 text-xs text-amber-700">LLM unavailable: using fallback</p>}
          </div>
        </div>
        <div className="flex items-start gap-3 rounded-xl border border-emerald-200/80 bg-emerald-50/70 p-3.5">
          <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg bg-emerald-600 text-white shadow-xs">
            <ScanText className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wider text-emerald-700">Handwriting OCR</p>
            <p className="mt-0.5 truncate font-bold text-slate-900">
              {status.ocr.trocr_loaded ? 'TrOCR (loaded)' : status.ocr.trocr_error ? 'Tesseract fallback' : 'TrOCR on first use'}
            </p>
          </div>
        </div>
        <div className="flex items-start gap-3 rounded-xl border border-amber-200/80 bg-amber-50/70 p-3.5">
          <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg bg-amber-500 text-white shadow-xs">
            <Database className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wider text-amber-800">Embeddings</p>
            <p className="mt-0.5 truncate font-mono text-xs font-bold text-slate-900">{status.embeddings}</p>
          </div>
        </div>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        {status.grader.models?.filter((item) => item.id === 'microsoft' || item.id === 'meta').map((item) => (
          <div key={item.id} className="rounded-xl border border-slate-200/80 bg-white p-3.5 text-sm">
            <div className="flex items-center justify-between gap-2">
              <p className="font-semibold text-slate-900">{item.label}</p>
              <Badge variant={item.available ? 'success' : 'warning'}>{item.available ? (item.runtime?.loaded ? 'loaded' : 'ready') : 'not installed'}</Badge>
            </div>
            <p className="mt-1.5 text-xs text-slate-500">{item.available ? `${item.base_model}${item.adapter ? ' + trained adapter' : ''}` : item.issues?.[0]}</p>
          </div>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        <span className="text-xs font-medium text-slate-500 mr-1">Indexed chapters:</span>
        {subjects.map(([name, info]) => (
          <Badge key={name} variant={info.pending ? 'warning' : info.failed ? 'danger' : 'secondary'}>
            {info.pending ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
            <span className="capitalize">{name}:</span> {info.ready} PDFs · {info.passages} passages{info.pending ? ` · indexing ${info.pending}` : ''}{info.failed ? ` · ${info.failed} failed` : ''}
          </Badge>
        ))}
      </div>
    </Card>
  );
}

export default SystemStatus;
