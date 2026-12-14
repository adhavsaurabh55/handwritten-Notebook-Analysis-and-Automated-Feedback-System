import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AlertTriangle, BadgeCheck, BookOpen, CheckCircle2, FileText, Loader2, MessageSquareText, RefreshCw, Sparkles } from 'lucide-react';

import { Button, Card, PageHeader, SubmissionPageImage } from '../../components/common';
import axiosInstance from '../../services/axios';
import { errorMessage, graderLabel, percent, statusLabel } from '../../utils/format';

function PointList({ title, points, tone }) {
  const styles = {
    green: 'text-emerald-800 bg-emerald-50/70 border-emerald-200/70',
    amber: 'text-amber-800 bg-amber-50/70 border-amber-200/70',
    red: 'text-rose-800 bg-rose-50/70 border-rose-200/70',
    blue: 'text-blue-800 bg-blue-50/70 border-blue-200/70',
  };
  return (
    <div className={`rounded-xl border p-4 ${styles[tone]}`}>
      <h4 className="text-xs font-bold uppercase tracking-wider">{title}</h4>
      {points?.length ? (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
          {points.map((point, index) => <li key={`${title}-${index}`}>{point}</li>)}
        </ul>
      ) : <p className="mt-2 text-sm text-slate-500">None noted.</p>}
    </div>
  );
}

function DetailedFeedback() {
  const { id } = useParams();
  const [submission, setSubmission] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const processing = submission?.status === 'PROCESSING';

  useEffect(() => {
    let active = true;
    axiosInstance.get(`/student/feedback/${id}`)
      .then(({ data }) => {
        if (active) setSubmission(data);
      })
      .catch((requestError) => {
        if (active) setError(errorMessage(requestError));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [id, reloadKey]);

  useEffect(() => {
    if (!processing) return undefined;
    const timer = setTimeout(() => setReloadKey((value) => value + 1), 2000);
    return () => clearTimeout(timer);
  }, [processing, reloadKey]);

  const retry = async () => {
    setRetrying(true);
    try {
      await axiosInstance.post(`/student/submissions/${id}/retry`);
      setReloadKey((value) => value + 1);
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setRetrying(false);
    }
  };

  if (loading) {
    return <p className="flex items-center gap-2 py-12 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading evaluation…</p>;
  }
  if (error) {
    return <Card><p role="alert" className="text-rose-700">{error}</p></Card>;
  }

  const report = submission?.evaluation;
  return (
    <div className="space-y-6 pb-8">
      <PageHeader
        title="Syllabus-Grounded Feedback"
        description="Review the answer-level marks, reasoning, OCR warnings, and chapter evidence."
        actions={<Link to="/student/results"><Button variant="outline">All submissions</Button></Link>}
      />

      <Card className="border-t-4 border-t-blue-600 bg-gradient-to-br from-white via-sky-50/40 to-teal-50/40">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-bold uppercase tracking-wider text-blue-700">{submission.subject} · {submission.chapter || report?.chapter || 'Chapter not specified'}</p>
            <h2 className="mt-1 text-xl font-bold tracking-tight text-slate-900">{report?.topic || 'Evaluation status'}</h2>
            <p className="mt-1 text-sm text-slate-500">Submission #{submission.id} · {statusLabel(submission.status)}</p>
            {report && (
              <p className="mt-1.5 text-xs text-slate-500">
                Text read by {submission.ocr_method === 'text_layer' ? 'PDF text layer' : (submission.ocr_method || 'OCR')} (<span className="font-mono">{percent(submission.ocr_confidence)}</span> confidence) · graded by {graderLabel(report.model_source)}
              </p>
            )}
          </div>
          {report && (
            <div className="rounded-2xl bg-gradient-to-br from-blue-700 to-indigo-700 px-5 py-3 text-right text-white shadow-sm">
              <p className="font-mono text-2xl font-bold">{submission.final_marks ?? report.marks_obtained} / {submission.max_marks ?? report.maximum_marks}</p>
              <p className="text-xs font-semibold text-blue-100">{submission.teacher_marks != null ? 'Final marks (teacher)' : 'AI-suggested marks'}</p>
              {submission.teacher_marks != null && submission.marks !== submission.teacher_marks && <p className="text-xs text-amber-200">AI suggested {submission.marks}</p>}
            </div>
          )}
        </div>
      </Card>

      {submission.teacher_marks != null && (
        <Card className="border-emerald-200/80 bg-emerald-50/40">
          <p className="flex items-center gap-2 text-sm font-semibold text-emerald-800"><BadgeCheck className="h-4 w-4" />Reviewed by {submission.reviewed_by || 'your teacher'}</p>
          {submission.teacher_comment && <p className="mt-2 text-sm text-slate-700">{submission.teacher_comment}</p>}
        </Card>
      )}
      {submission.status === 'PROCESSING' && (
        <Card><p className="flex items-center gap-2 text-sm text-slate-600"><Loader2 className="h-4 w-4 animate-spin text-blue-700" />OCR and grading are still processing.</p></Card>
      )}
      {submission.error_message && (
        <Card className="border-amber-200/80 bg-amber-50/50">
          <p role="alert" className="flex items-start gap-2 text-sm text-amber-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />{submission.error_message}
          </p>
        </Card>
      )}
      {!report && submission.status !== 'PROCESSING' && (
        <Card>
          <p className="text-sm text-slate-600">No mark was assigned automatically. A teacher can review the original PDF{submission.reviewed_at ? '.' : ', or you can retry processing.'}</p>
          {!submission.reviewed_at && <Button className="mt-3" variant="outline" loading={retrying} icon={<RefreshCw className="h-4 w-4" />} onClick={retry}>Retry processing</Button>}
        </Card>
      )}
      {!report && submission.status !== 'PROCESSING' && (
        <Card>
          <h3 className="mb-3 text-sm font-semibold text-slate-800">Original answer sheet</h3>
          <SubmissionPageImage url={`/student/submissions/${submission.id}/page-image?page=1`} />
        </Card>
      )}

      {report?.answers?.map((answer, index) => (
        <Card key={`${submission.id}-${index}`}>
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-blue-700">Answer {index + 1} · {answer.topic}</p>
              <h3 className="mt-1 text-base font-bold text-slate-900">{answer.question}</h3>
            </div>
            <p className="rounded-xl border border-blue-200/80 bg-blue-50 px-4 py-2 font-mono text-lg font-bold text-blue-700">
              {answer.marks_obtained} / {answer.maximum_marks}
            </p>
          </div>

          {answer.ocr_confidence_warning && (
            <p className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              OCR confidence is low ({answer.ocr_confidence == null ? 'unavailable' : `${Math.round(answer.ocr_confidence * 100)}%`});
              verify the recognized text before accepting this mark.
            </p>
          )}

          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-slate-200/80 bg-slate-50 bg-notebook-lines p-4">
              <p className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <FileText className="h-4 w-4" />Recognized student answer
                {report.corrected_ocr_text && <span className="text-emerald-700">Verified by teacher</span>}
              </p>
              <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">{answer.student_answer || 'No readable text recognized.'}</p>
              {report.corrected_ocr_text && report.original_ocr_text && (
                <p className="mt-3 border-t border-slate-200 pt-2 text-xs text-slate-500">
                  Original OCR ({percent(report.original_ocr_confidence ?? submission.ocr_confidence)}): {report.original_ocr_text}
                </p>
              )}
            </div>
            <div className="rounded-xl border border-slate-200/80 bg-slate-50 p-4">
              <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Original answer sheet</p>
              <SubmissionPageImage url={`/student/submissions/${submission.id}/page-image?page=1`} />
            </div>
          </div>

          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <PointList title="Correct concepts" points={answer.correct_points} tone="green" />
            <PointList title="Missing concepts" points={answer.missing_points} tone="amber" />
            <PointList title="Incorrect reasoning" points={answer.incorrect_points} tone="red" />
            <PointList title="Suggestions" points={answer.suggestions} tone="blue" />
          </div>

          <div className="mt-5 rounded-xl border border-teal-200/80 bg-teal-50/60 p-4">
            <h4 className="flex items-center gap-2 text-sm font-semibold text-teal-900">
              <MessageSquareText className="h-4 w-4 text-teal-700" />Teacher-style feedback
            </h4>
            <p className="mt-2 text-sm leading-relaxed text-slate-700">{answer.teacher_feedback}</p>
            <p className="mt-3 flex items-center gap-2 text-xs text-slate-500">
              <Sparkles className="h-3.5 w-3.5 text-teal-700" />Conceptual understanding: {answer.conceptual_understanding} · graded by {graderLabel(answer.grader)}
            </p>
          </div>

          {answer.justification && (
            <div className="mt-4 rounded-xl border border-slate-200/80 bg-slate-50 p-4">
              <h4 className="text-sm font-semibold text-slate-800">Why these marks?</h4>
              <p className="mt-1 text-sm leading-relaxed text-slate-700">{answer.justification}</p>
            </div>
          )}

          {answer.marking_scheme?.length > 0 && (
            <details className="mt-4 rounded-xl border border-slate-200/80 p-4">
              <summary className="cursor-pointer text-sm font-semibold text-slate-800">
                Expected answer and marking scheme ({answer.question_type?.replace('_', ' ')} · {answer.maximum_marks} marks)
              </summary>
              <p className="mt-2 text-sm text-slate-700"><strong>Expected answer (from the syllabus): </strong>{answer.reference_answer}</p>
              <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm text-slate-600">
                {answer.marking_scheme.map((item, schemeIndex) => (
                  <li key={schemeIndex}>{item.point} <span className="font-mono text-xs text-slate-400">({item.marks} mark{item.marks === 1 ? '' : 's'})</span></li>
                ))}
              </ol>
            </details>
          )}

          {answer.low_evidence && (
            <p role="status" className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              Weak syllabus evidence was found for this question, so a teacher should check this mark.
            </p>
          )}

          <div className="mt-5">
            <h4 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <BookOpen className="h-4 w-4 text-blue-700" />Syllabus references
            </h4>
            {answer.syllabus_references?.length ? (
              <ul className="mt-2 space-y-1 text-sm text-slate-600">
                {answer.syllabus_references.map((reference, referenceIndex) => (
                  <li key={`${reference.source_pdf}-${reference.page}-${referenceIndex}`}>
                    {reference.chapter} · {reference.topic} · page {reference.page} · <span className="font-mono text-xs text-slate-500">{reference.source_pdf}</span>
                  </li>
                ))}
              </ul>
            ) : <p className="mt-2 text-sm text-slate-500">No source passage was attached.</p>}
          </div>
        </Card>
      ))}

      <Card className="bg-slate-50/70">
        <p className="flex items-start gap-2 text-xs text-slate-500">
          <CheckCircle2 className="mt-0.5 h-4 w-4 flex-shrink-0 text-teal-600" />
          Marks are AI suggestions grounded in retrieved syllabus passages. A teacher should verify them,
          especially when OCR is uncertain. This system has not been calibrated against teacher-scored answers.
        </p>
      </Card>
    </div>
  );
}

export default DetailedFeedback;
