import { useCallback, useEffect, useRef, useState } from 'react';
import { BookOpen, FileText, Loader2, RefreshCw, Trash2, UploadCloud } from 'lucide-react';

import { Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';

const subjects = [
  { id: 'english', label: 'English' },
  { id: 'maths', label: 'Mathematics' },
  { id: 'evs', label: 'Environmental Studies (EVS)' },
];

const chapterNameFromFile = (file) => file.name.replace(/\.pdf$/i, '').replace(/[_-]+/g, ' ').trim();

function SyllabusManager() {
  const fileInputRef = useRef(null);
  const replaceInputRef = useRef(null);
  const [subject, setSubject] = useState('english');
  const [files, setFiles] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [replaceTarget, setReplaceTarget] = useState(null);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const fetchDocuments = useCallback(
    () => axiosInstance.get(`/teacher/syllabus/${subject}/documents`),
    [subject],
  );

  const loadDocuments = useCallback(async (showLoading = false) => {
    if (showLoading) setLoading(true);
    try {
      const { data } = await fetchDocuments();
      setDocuments(data.documents);
      setError('');
    } catch (requestError) {
      setError(requestError.response?.data?.detail || requestError.message);
    } finally {
      setLoading(false);
    }
  }, [fetchDocuments]);

  useEffect(() => {
    let active = true;
    const fetch = async () => {
      try {
        const { data } = await fetchDocuments();
        if (active) {
          setDocuments(data.documents);
          setError('');
        }
      } catch (requestError) {
        if (active) setError(requestError.response?.data?.detail || requestError.message);
      } finally {
        if (active) setLoading(false);
      }
    };
    void fetch();
    return () => {
      active = false;
    };
  }, [fetchDocuments]);

  useEffect(() => {
    if (!documents.some((document) => ['queued', 'processing', 'updating'].includes(document.status))) return undefined;
    const timer = setInterval(loadDocuments, 3000);
    return () => clearInterval(timer);
  }, [documents, loadDocuments]);

  const uploadFiles = async () => {
    if (!files.length) {
      setError('Select one or more chapter PDFs first.');
      return;
    }
    setUploading(true);
    setError('');
    setMessage('');
    const failures = [];
    for (const file of files) {
      const body = new FormData();
      body.append('file', file);
      body.append('chapter', chapterNameFromFile(file));
      try {
        await axiosInstance.post(`/teacher/syllabus/${subject}/documents`, body, {
          headers: { 'Content-Type': 'multipart/form-data' },
        });
      } catch (requestError) {
        failures.push(`${file.name}: ${requestError.response?.data?.detail || requestError.message}`);
      }
    }
    setFiles([]);
    if (fileInputRef.current) fileInputRef.current.value = '';
    setMessage(`${files.length - failures.length} chapter PDF(s) queued for indexing.`);
    setError(failures.join('\n'));
    setUploading(false);
    await loadDocuments();
  };

  const removeDocument = async (document) => {
    if (!window.confirm(`Remove "${document.chapter}" from the syllabus index?`)) return;
    setError('');
    try {
      await axiosInstance.delete(`/teacher/syllabus/${subject}/documents/${document.id}`);
      setMessage(`Removed ${document.chapter} from the active syllabus index.`);
      await loadDocuments();
    } catch (requestError) {
      setError(requestError.response?.data?.detail || requestError.message);
    }
  };

  const startReplacement = (document) => {
    setReplaceTarget(document);
    replaceInputRef.current?.click();
  };

  const replaceDocument = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || !replaceTarget) return;
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setError('Choose a PDF file.');
      return;
    }
    const body = new FormData();
    body.append('file', file);
    body.append('chapter', chapterNameFromFile(file));
    setError('');
    setMessage(`Updating ${replaceTarget.chapter}…`);
    try {
      await axiosInstance.put(
        `/teacher/syllabus/${subject}/documents/${replaceTarget.id}`,
        body,
        { headers: { 'Content-Type': 'multipart/form-data' } },
      );
      setMessage(`Replacement queued for ${file.name}.`);
      await loadDocuments();
    } catch (requestError) {
      setError(requestError.response?.data?.detail || requestError.message);
    } finally {
      setReplaceTarget(null);
    }
  };

  return (
    <div className="space-y-6 pb-8">
      <PageHeader
        title="Syllabus Knowledge"
        description="Upload, update, and remove chapter PDFs used by subject-specific semantic retrieval."
      />

      <Card className="border-t-4 border-t-indigo-600">
        <div className="grid gap-4 sm:grid-cols-[1fr_2fr]">
          <label className="text-sm font-medium text-slate-700">
            Subject
            <select
              value={subject}
              onChange={(event) => {
                setSubject(event.target.value);
                setDocuments([]);
                setLoading(true);
                setError('');
              }}
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20"
            >
              {subjects.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
          </label>
          <div>
            <label className="block text-sm font-medium text-slate-700">Chapter PDFs</label>
            <div className="mt-1.5 flex flex-wrap gap-3">
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,application/pdf"
                multiple
                onChange={(event) => setFiles(Array.from(event.target.files || []))}
                className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50/70 p-2 text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-blue-700 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-white hover:file:bg-blue-800"
              />
              <Button variant="primary" disabled={uploading || !files.length} onClick={uploadFiles}>
                {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <UploadCloud className="h-4 w-4" />}
                Upload and index
              </Button>
            </div>
            <p className="mt-2 text-xs text-slate-500">
              Select multiple PDFs. Chapter names default to each filename. Scanned PDFs require Tesseract OCR.
            </p>
            <input ref={replaceInputRef} type="file" accept=".pdf,application/pdf" className="hidden" onChange={replaceDocument} />
          </div>
        </div>
        {error && <p role="alert" className="mt-4 whitespace-pre-wrap rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
        {message && <p role="status" className="mt-4 rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm font-medium text-blue-800">{message}</p>}
      </Card>

      <Card>
        <div className="mb-4 flex items-center justify-between gap-4 border-b border-slate-100 pb-4">
          <div>
            <h2 className="flex items-center gap-2 font-semibold text-slate-900">
              <BookOpen className="h-5 w-5 text-blue-700" />
              {subjects.find((item) => item.id === subject)?.label} chapters
            </h2>
            <p className="mt-1 text-sm text-slate-500">Each document is indexed with chapter, topic, source PDF, and page metadata.</p>
          </div>
          <button type="button" onClick={() => loadDocuments(true)} className="rounded-xl border border-slate-200 p-2 text-blue-700 hover:bg-blue-50 transition-colors" aria-label="Refresh syllabus list">
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
        {loading && !documents.length ? (
          <p className="flex items-center gap-2 py-8 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin text-blue-700" />Loading indexed chapters…</p>
        ) : documents.length ? (
          <ul className="divide-y divide-slate-100">
            {documents.map((document) => (
              <li key={document.id} className="flex flex-wrap items-center gap-3 py-3.5 px-2 -mx-2 rounded-xl hover:bg-slate-50/80 transition-colors">
                <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-700 border border-blue-100">
                  <FileText className="h-4 w-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-slate-900">{document.chapter}</p>
                  <p className="truncate text-xs text-slate-500">
                    <span className="font-mono">{document.source_pdf}</span> · {document.chunk_count} passages · {document.managed ? 'Uploaded' : 'Bundled'}
                  </p>
                  {document.error && <p className="mt-1 text-xs text-rose-600">{document.error}</p>}
                </div>
                <span className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                  document.status === 'ready' ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                    : document.status === 'failed' ? 'border-rose-200 bg-rose-50 text-rose-700'
                      : 'border-amber-200 bg-amber-50 text-amber-800'
                }`}>
                  {document.status}
                </span>
                {document.managed && (
                  <button type="button" onClick={() => startReplacement(document)} className="text-xs font-semibold text-blue-700 hover:underline">
                    Replace
                  </button>
                )}
                <button type="button" onClick={() => removeDocument(document)} className="rounded-lg p-2 text-rose-600 hover:bg-rose-50 transition-colors" aria-label={`Remove ${document.chapter}`}>
                  <Trash2 className="h-4 w-4" />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="py-8 text-center text-sm text-slate-500">No chapter PDFs are indexed for this subject yet.</p>
        )}
      </Card>
    </div>
  );
}

export default SyllabusManager;
