import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, Clock, FileText, Loader2 } from 'lucide-react';

import { Badge, Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';
import { errorMessage, statusLabel, statusVariant } from '../../utils/format';

function StudentResults() {
  const [submissions, setSubmissions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    axiosInstance.get('/student/marks')
      .then(({ data }) => {
        if (active) setSubmissions(data);
      })
      .catch((requestError) => {
        if (active) setError(errorMessage(requestError));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  return (
    <div className="space-y-6 pb-8">
      <PageHeader title="My Evaluations" description="Review real submissions and syllabus-grounded feedback." />
      {error && <Card><p role="alert" className="text-sm text-rose-700">{error}</p></Card>}
      {loading ? (
        <p className="flex items-center gap-2 py-10 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading submissions…</p>
      ) : submissions.length ? (
        <div className="space-y-4">
          {submissions.map((submission) => (
            <Card key={submission.id} hover className="border-l-4 border-l-blue-600">
              <div className="flex flex-wrap items-center gap-4">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-blue-600 text-white shadow-xs">
                  <FileText className="h-5 w-5" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="font-semibold text-slate-900">{submission.subject} · {submission.chapter || 'Chapter not specified'}</p>
                  <p className="mt-1 flex items-center gap-1.5 text-xs text-slate-600">
                    <BookOpen className="h-3.5 w-3.5 text-slate-400" />{submission.question || 'Question read from uploaded PDF'}
                  </p>
                  <p className="mt-1 text-xs text-slate-400">
                    Submitted {new Date(submission.created_at).toLocaleString()}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2.5">
                  {submission.reviewed_at && <Badge variant="info">Teacher reviewed</Badge>}
                  <Badge variant={statusVariant(submission.status)}>{statusLabel(submission.status)}</Badge>
                  {submission.final_marks != null && (
                    <span className="rounded-xl bg-blue-50 border border-blue-200/70 px-3 py-1 font-mono text-base font-bold text-blue-700">
                      {submission.final_marks} / {submission.max_marks}
                    </span>
                  )}
                  {['PROCESSING', 'REVIEW_REQUIRED'].includes(submission.status) && <Clock className="h-4 w-4 text-amber-600" />}
                </div>
                <Link to={`/student/feedback/${submission.id}`}>
                  <Button variant="outline" size="sm">View feedback</Button>
                </Link>
              </div>
              {submission.error_message && <p className="mt-3 rounded-xl bg-amber-50 border border-amber-200/70 px-3 py-2 text-sm text-amber-800">{submission.error_message}</p>}
            </Card>
          ))}
        </div>
      ) : (
        <Card>
          <div className="py-10 text-center">
            <p className="font-semibold text-slate-900">No submissions yet</p>
            <p className="mt-1 text-sm text-slate-500">Upload a handwritten answer PDF to receive syllabus-based feedback.</p>
            <Link to="/student/upload" className="mt-4 inline-block"><Button variant="primary">Upload answer PDF</Button></Link>
          </div>
        </Card>
      )}
    </div>
  );
}

export default StudentResults;
