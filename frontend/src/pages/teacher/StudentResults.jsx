import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, BookOpen, CheckCircle2, ExternalLink, FileText, Loader2 } from 'lucide-react';

import { Badge, Button, Card, PageHeader, SubmissionPageImage } from '../../components/common';
import axiosInstance from '../../services/axios';
import { errorMessage, graderLabel, openBlob, percent, statusLabel, statusVariant, subjectLabel } from '../../utils/format';

function ReviewForm({ submission, onSaved }) {
  const maximum = submission.max_marks || 5;
  const [marks, setMarks] = useState(String(submission.final_marks ?? submission.marks ?? 0));
  const [comment, setComment] = useState(submission.teacher_comment || '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const save = async (event) => {
    event.preventDefault();
    setError('');
    setSaving(true);
    try {
      const { data } = await axiosInstance.put(`/teacher/submissions/${submission.id}/review`, { marks: Number(marks), comment });
      onSaved(data);
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} className="mt-4 rounded-2xl border border-emerald-200 border-t-4 border-t-emerald-500 bg-emerald-50/50 p-4">
      <p className="text-sm font-bold text-emerald-950">Teacher review</p>
      <p className="text-xs text-slate-600">Confirm or change the final marks. Your decision replaces the AI mark everywhere.</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-[140px_1fr_auto] sm:items-end">
        <label className="text-xs font-semibold uppercase tracking-wider text-slate-600">Final marks (0–{maximum})
          <input type="number" min="0" max={maximum} step="0.5" required value={marks} onChange={(event) => setMarks(event.target.value)}
            className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-sm font-semibold text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-2 focus:ring-emerald-600/20" />
        </label>
        <label className="text-xs font-semibold uppercase tracking-wider text-slate-600">Comment to student (optional)
          <input value={comment} maxLength={2000} onChange={(event) => setComment(event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-2 focus:ring-emerald-600/20" />
        </label>
        <Button type="submit" variant="secondary" loading={saving}>{submission.reviewed_at ? 'Update review' : 'Save review'}</Button>
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-rose-700">{error}</p>}
    </form>
  );
}

function OcrCorrectionForm({ submission, onSaved }) {
  const [text, setText] = useState(submission.evaluation?.corrected_ocr_text || submission.extracted_text || '');
  const [question, setQuestion] = useState(submission.question || '');
  const [chapter, setChapter] = useState(submission.chapter || '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const regrade = async (event) => {
    event.preventDefault();
    setError('');
    setSaving(true);
    try {
      const { data } = await axiosInstance.put(`/teacher/submissions/${submission.id}/regrade`, {
        extracted_text: text,
        question,
        chapter,
      });
      onSaved(data);
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setSaving(false);
    }
  };

  return (
    <details open={Boolean(submission.evaluation?.ocr_confidence_warning || !submission.evaluation)} className="mt-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4">
      <summary className="cursor-pointer text-sm font-semibold text-slate-800">
        Inspect answer image and correct recognized text before re-grading
      </summary>
      <div className="mt-3 grid gap-4 md:grid-cols-2">
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Original answer sheet</p>
          <SubmissionPageImage url={`/teacher/submissions/${submission.id}/page-image?page=1`} />
        </div>
        <form onSubmit={regrade} className="space-y-3">
          {submission.extracted_text && (
            <p className="text-xs text-slate-500">
              <strong>Original OCR ({percent(submission.evaluation?.original_ocr_confidence ?? submission.ocr_confidence)}): </strong>
              {submission.evaluation?.original_ocr_text || submission.extracted_text}
            </p>
          )}
          <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600">
            Corrected recognized text
            <textarea
              rows={4}
              required
              value={text}
              onChange={(event) => setText(event.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20"
            />
          </label>
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="block text-xs font-medium text-slate-600">
              Question
              <input value={question} onChange={(event) => setQuestion(event.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-sm" />
            </label>
            <label className="block text-xs font-medium text-slate-600">
              Chapter
              <input value={chapter} onChange={(event) => setChapter(event.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-sm" />
            </label>
          </div>
          {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
          <Button type="submit" size="sm" variant="outline" loading={saving}>Re-grade with corrected text</Button>
        </form>
      </div>
    </details>
  );
}

function SubmissionCard({ submission, onSaved }) {
  const [pdfError, setPdfError] = useState('');
  const reviewable = submission.status !== 'PROCESSING';
  const warn = submission.evaluation?.ocr_confidence_warning;
  const lowEvidence = submission.evaluation?.answers?.some((answer) => answer.low_evidence);
  return (
    <Card className="border-l-4 border-l-blue-600">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white shadow-xs">
          <FileText className="h-5 w-5" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-slate-900">{submission.student_name || `Student #${submission.student_id}`} · {subjectLabel(submission.subject)} · {submission.chapter || 'Chapter not specified'}</p>
          <p className="mt-0.5 text-xs text-slate-500">
            {new Date(submission.created_at).toLocaleString()} · OCR: {submission.ocr_method || 'n/a'} (<span className="font-mono">{percent(submission.ocr_confidence)}</span>) · {submission.evaluation ? graderLabel(submission.evaluation.model_source) : 'not graded'}
          </p>
        </div>
        {warn && <Badge variant="warning">Low OCR confidence</Badge>}
        {lowEvidence && <Badge variant="warning">Verify chapter / evidence</Badge>}
        {submission.reviewed_at && <Badge variant="info"><CheckCircle2 className="h-3 w-3" />Reviewed</Badge>}
        <Badge variant={statusVariant(submission.status)}>{statusLabel(submission.status)}</Badge>
        {submission.final_marks != null && (
          <span className="rounded-xl bg-blue-50 border border-blue-200/70 px-3 py-1 font-mono text-sm font-bold text-blue-700">
            {submission.final_marks}/{submission.max_marks}
            {submission.teacher_marks != null && submission.marks != null && submission.marks !== submission.teacher_marks && <span className="ml-1.5 text-xs font-normal text-slate-500">(AI: {submission.marks})</span>}
          </span>
        )}
        <Button size="sm" variant="outline" icon={<ExternalLink className="h-3.5 w-3.5" />}
          onClick={() => openBlob(axiosInstance, `/teacher/submissions/${submission.id}/pdf`).catch((error) => setPdfError(errorMessage(error)))}>Original PDF</Button>
      </div>
      {pdfError && <p role="alert" className="mt-2 text-sm text-rose-700">{pdfError}</p>}
      {submission.error_message && <p className="mt-3 flex items-start gap-2 rounded-xl bg-amber-50 border border-amber-200/70 px-3 py-2 text-sm text-amber-800"><AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />{submission.error_message}</p>}
      {submission.extracted_text && !submission.evaluation && (
        <p className="mt-3 whitespace-pre-wrap rounded-xl border border-slate-200/80 bg-slate-50 p-3.5 text-sm text-slate-700"><strong>Recognized text: </strong>{submission.extracted_text}</p>
      )}
      {submission.evaluation?.answers?.map((answer, index) => (
        <details key={`${submission.id}-${index}`} className="mt-4 rounded-xl border border-slate-200/80 bg-slate-50/40 p-4">
          <summary className="cursor-pointer text-sm font-semibold text-slate-800">Q{index + 1}: {answer.question} — <span className="font-mono text-blue-700">{answer.marks_obtained}/{answer.maximum_marks}</span></summary>
          <div className="mt-4 space-y-3 text-sm text-slate-700">
            <p className="whitespace-pre-wrap rounded-lg bg-white border border-slate-200/70 p-3"><strong>Recognized answer: </strong>{answer.student_answer || '(none)'}</p>
            {answer.justification && <p><strong>Why these marks: </strong>{answer.justification}</p>}
            <p><strong>Feedback: </strong>{answer.teacher_feedback}</p>
            {answer.missing_points?.length > 0 && <p><strong>Missing: </strong>{answer.missing_points.join(' · ')}</p>}
            {answer.incorrect_points?.length > 0 && <p className="text-rose-700"><strong>Flagged: </strong>{answer.incorrect_points.join(' · ')}</p>}
            <div>
              <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-600"><BookOpen className="h-4 w-4 text-blue-700" />Evidence</p>
              <ul className="mt-1 text-xs text-slate-500 space-y-0.5">
                {answer.syllabus_references.map((reference, referenceIndex) => (
                  <li key={referenceIndex}>{reference.chapter}, {reference.topic}, page {reference.page} ({reference.source_pdf})</li>
                ))}
              </ul>
            </div>
          </div>
        </details>
      ))}
      {submission.teacher_comment && <p className="mt-3 text-sm text-slate-700"><strong>Your comment: </strong>{submission.teacher_comment}</p>}
      {reviewable && <OcrCorrectionForm submission={submission} onSaved={onSaved} />}
      {reviewable && <ReviewForm key={`${submission.id}-${submission.reviewed_at}`} submission={submission} onSaved={onSaved} />}
    </Card>
  );
}

function TeacherStudentResults() {
  const [submissions, setSubmissions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('all');

  useEffect(() => {
    let active = true;
    axiosInstance.get('/teacher/class-results')
      .then(({ data }) => { if (active) setSubmissions(data); })
      .catch((requestError) => { if (active) setError(errorMessage(requestError)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const needsReview = (s) => !s.reviewed_at && (
    ['REVIEW_REQUIRED', 'FAILED'].includes(s.status)
    || s.evaluation?.ocr_confidence_warning
    || s.evaluation?.answers?.some((answer) => answer.low_evidence)
  );
  const visible = useMemo(() => submissions.filter((s) => (filter === 'review' ? needsReview(s) : filter === 'reviewed' ? s.reviewed_at : true)), [submissions, filter]);
  const replace = (updated) => setSubmissions((current) => current.map((item) => (item.id === updated.id ? updated : item)));

  return (
    <div className="space-y-6 pb-8">
      <PageHeader title="Student Results" description="Check the recognised text against the original PDF, then confirm or adjust the AI-suggested marks." />
      <div className="flex flex-wrap gap-2">
        {[['all', 'All'], ['review', 'Needs review'], ['reviewed', 'Reviewed']].map(([id, label]) => (
          <button key={id} type="button" onClick={() => setFilter(id)}
            className={`rounded-full border px-4 py-1.5 text-sm font-semibold transition-all ${filter === id ? 'border-transparent bg-gradient-to-r from-blue-700 to-indigo-700 text-white shadow-sm' : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'}`}>{label}</button>
        ))}
      </div>
      {error && <Card><p role="alert" className="text-sm text-rose-700">{error}</p></Card>}
      {loading ? (
        <p className="flex items-center gap-2 py-8 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading class results…</p>
      ) : visible.length ? visible.map((submission) => <SubmissionCard key={submission.id} submission={submission} onSaved={replace} />) : (
        <Card><p className="py-8 text-center text-sm text-slate-500">{filter === 'all' ? 'No student submissions yet.' : 'Nothing in this list.'}</p></Card>
      )}
    </div>
  );
}

export default TeacherStudentResults;
