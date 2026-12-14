import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { BookOpen, FileText, Loader2, UploadCloud } from 'lucide-react';

import { Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';
import { MARK_OPTIONS, errorMessage } from '../../utils/format';
import ModelSelector from '../../components/ModelSelector';

const MAX_FILE_SIZE = 20 * 1024 * 1024;
const subjects = [
  { id: 'english', label: 'English' },
  { id: 'maths', label: 'Mathematics' },
  { id: 'evs', label: 'Environmental Studies (EVS)' },
];

const SAMPLES = [
  { file: 'english_good_answers.pdf', label: 'English · typed, good answers', subject: 'english', chapter: "Papa's Spectacles" },
  { file: 'english_weak_answers.pdf', label: 'English · typed, wrong answers', subject: 'english', chapter: "Papa's Spectacles" },
  { file: 'evs_super_senses.pdf', label: 'EVS · typed answer', subject: 'evs', chapter: 'Super Senses' },
  { file: 'maths_arithmetic.pdf', label: 'Maths · arithmetic (one wrong)', subject: 'maths', chapter: 'Fractions' },
  { file: 'scanned_evs_sample.pdf', label: 'EVS · scanned page (needs OCR)', subject: 'evs', chapter: 'Super Senses' },
];

function UploadNotebook() {
  const fileInputRef = useRef(null);
  const navigate = useNavigate();
  const [file, setFile] = useState(null);
  const [subject, setSubject] = useState('auto');
  const [model, setModel] = useState('auto');
  const [maxMarks, setMaxMarks] = useState(5);
  const [chapter, setChapter] = useState('');
  const [question, setQuestion] = useState('');
  const [error, setError] = useState('');
  const [uploading, setUploading] = useState(false);
  const [status, setStatus] = useState('');
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const loadSample = async (sampleFile) => {
    const sample = SAMPLES.find((item) => item.file === sampleFile);
    if (!sample) return;
    try {
      const response = await fetch(`/demo/${sample.file}`);
      if (!response.ok) throw new Error('Sample file not found.');
      const blob = await response.blob();
      setFile(new File([blob], sample.file, { type: 'application/pdf' }));
      setSubject(sample.subject);
      setChapter(sample.chapter);
      setError('');
    } catch (sampleError) {
      setError(errorMessage(sampleError));
    }
  };

  const selectFile = (selectedFile) => {
    if (!selectedFile) return;
    if (!selectedFile.name.toLowerCase().endsWith('.pdf')) {
      setError('Choose a PDF file.');
      return;
    }
    if (selectedFile.size > MAX_FILE_SIZE) {
      setError('Notebook PDFs must be 20 MB or smaller.');
      return;
    }
    setError('');
    setFile(selectedFile);
  };

  const wait = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

  const waitForEvaluation = async (submissionId) => {
    for (let attempt = 0; attempt < 150; attempt += 1) {
      await wait(2000);
      if (!mounted.current) return;
      const { data } = await axiosInstance.get(`/student/submissions/${submissionId}/status`);
      setStatus(data.status === 'PROCESSING' ? 'Recognizing handwriting and checking syllabus evidence…' : data.status);
      if (data.status === 'COMPLETED' || data.status === 'REVIEW_REQUIRED') {
        navigate(`/student/feedback/${submissionId}`);
        return;
      }
      if (data.status === 'FAILED') {
        throw new Error(data.error_message || 'The submission could not be evaluated.');
      }
    }
    throw new Error('Evaluation is taking longer than expected. Check your results page later.');
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!file) {
      setError('Select a PDF file.');
      return;
    }
    if (!question.trim() && !chapter.trim()) {
      setError('Enter a question or chapter, or include question/answer labels in the PDF.');
      return;
    }

    setError('');
    setUploading(true);
    setStatus('Uploading PDF…');
    const body = new FormData();
    body.append('file', file);
    body.append('subject', subject);
    body.append('chapter', chapter);
    body.append('question', question);
    body.append('model', model);
    body.append('max_marks', String(maxMarks));

    try {
      const { data } = await axiosInstance.post('/student/upload', body, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setStatus('PDF received. Extracting handwriting and retrieving chapter knowledge…');
      await waitForEvaluation(data.submission_id);
    } catch (requestError) {
      if (!mounted.current) return;
      setError(errorMessage(requestError));
      setUploading(false);
      setStatus('');
    }
  };

  return (
    <div className="space-y-6 pb-8">
      <PageHeader
        title="Upload Handwritten Notebook"
        description="Submit a student's answer PDF for OCR and syllabus-grounded review."
      />
      <Card className="border-t-4 border-t-blue-600">
        <div className="mb-6 flex flex-wrap items-center gap-3 rounded-2xl border border-sky-200 bg-gradient-to-r from-sky-50 to-indigo-50 p-4">
          <p className="text-sm font-semibold text-blue-950">Demo: no notebook handy?</p>
          <select aria-label="Load a sample PDF" defaultValue="" onChange={(event) => loadSample(event.target.value)} className="min-w-0 flex-1 rounded-xl border border-sky-200 bg-white px-3.5 py-2 text-sm text-slate-800 focus:border-blue-600 focus:outline-none">
            <option value="" disabled>Load a sample answer sheet…</option>
            {SAMPLES.map((item) => <option key={item.file} value={item.file}>{item.label}</option>)}
          </select>
        </div>
        <form className="space-y-5" onSubmit={handleSubmit}>
          <div
            role="button"
            tabIndex={0}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') fileInputRef.current?.click();
            }}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              selectFile(event.dataTransfer.files?.[0]);
            }}
            onClick={() => fileInputRef.current?.click()}
            className="group cursor-pointer rounded-2xl border-2 border-dashed border-sky-300 bg-sky-50/40 p-8 text-center transition-all hover:border-indigo-500 hover:bg-indigo-50/40"
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,application/pdf"
              className="hidden"
              onChange={(event) => selectFile(event.target.files?.[0])}
            />
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-600 to-teal-500 text-white shadow-sm group-hover:scale-105 transition-transform">
              <UploadCloud className="h-6 w-6" />
            </div>
            <p className="mt-3 font-semibold text-slate-900">Drop a PDF here or click to browse</p>
            <p className="mt-1 text-xs font-medium text-slate-500">PDF only · Maximum size 20 MB</p>
          </div>

          {file && (
            <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-100 text-blue-700">
                <FileText className="h-4 w-4" />
              </div>
              <span className="min-w-0 flex-1 truncate text-sm font-semibold text-slate-800">{file.name}</span>
              <button type="button" className="text-xs font-semibold text-rose-600 hover:text-rose-700" onClick={() => setFile(null)}>
                Remove
              </button>
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-slate-700">
              Subject
              <select
                required
                value={subject}
                onChange={(event) => setSubject(event.target.value)}
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20"
              >
                <option value="auto">Auto-detect from the question</option>
                {subjects.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-slate-700">
              Chapter or topic
              <input
                value={chapter}
                onChange={(event) => setChapter(event.target.value)}
                placeholder="e.g. Fractions"
                className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20"
              />
            </label>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <ModelSelector value={model} onChange={setModel} />
            <label className="block text-sm font-medium text-slate-700">
              Marks per question
              <select
                aria-label="Marks per question"
                value={maxMarks}
                onChange={(event) => setMaxMarks(Number(event.target.value))}
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20"
              >
                {MARK_OPTIONS.map((value) => <option key={value} value={value}>{value} mark{value === 1 ? '' : 's'}</option>)}
              </select>
              <span className="mt-1.5 block text-xs text-slate-500">Write “(3 marks)” after a question in the notebook to override this for that question.</span>
            </label>
          </div>

          <label className="block text-sm font-medium text-slate-700">
            Question (optional if the PDF labels each question and answer)
            <textarea
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              rows={3}
              placeholder="What concept should the answer address?"
              className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20"
            />
          </label>

          {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-700">{error}</p>}
          {status && (
            <p role="status" className="flex items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 p-3.5 text-sm font-medium text-blue-800">
              {uploading && <Loader2 className="h-4 w-4 animate-spin" />}
              {status}
            </p>
          )}

          <Button type="submit" variant="primary" size="lg" fullWidth disabled={uploading}>
            {uploading ? 'Processing submission…' : 'Submit for evaluation'}
          </Button>
        </form>
      </Card>

      <Card className="bg-slate-50/70">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl bg-teal-100/80 text-teal-700">
            <BookOpen className="h-4.5 w-4.5" />
          </div>
          <div>
            <h2 className="font-semibold text-slate-900">How evaluation works</h2>
            <p className="mt-1 text-sm leading-relaxed text-slate-600">
              Typed PDFs are read directly; scanned or handwritten pages are split into lines and read with TrOCR
              (Tesseract as a fallback). The evaluator retrieves passages from the selected subject&apos;s indexed chapters and
              returns a rubric-based score with evidence and OCR warnings. Write &quot;Q1: … Answer: …&quot; in the notebook to grade several
              questions at once. A teacher should review uncertain handwriting and every AI-suggested mark.
            </p>
          </div>
        </div>
      </Card>
    </div>
  );
}

export default UploadNotebook;
