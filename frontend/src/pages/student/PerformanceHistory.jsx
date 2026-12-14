import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { BarChart3, Loader2 } from 'lucide-react';

import { Badge, Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';

function PerformanceHistory() {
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
        if (active) setError(requestError.response?.data?.detail || requestError.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  const completed = submissions.filter((submission) => submission.status === 'COMPLETED' && submission.max_marks);
  const average = completed.length
    ? Math.round(completed.reduce((sum, item) => sum + (item.final_marks / item.max_marks) * 100, 0) / completed.length)
    : 0;

  return (
    <div className="space-y-6 pb-8">
      <PageHeader title="Performance History" description="A history of scores from completed, real submissions." />
      {error && <Card><p role="alert" className="text-sm text-rose-700">{error}</p></Card>}
      {loading ? (
        <p className="flex items-center gap-2 py-8 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading history…</p>
      ) : (
        <>
          <Card className="bg-gradient-to-r from-sky-50 via-blue-50/60 to-indigo-50/60 border-sky-200">
            <div className="flex flex-wrap items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-700 to-indigo-700 text-white shadow-sm">
                <BarChart3 className="h-6 w-6" />
              </div>
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-sky-800">Average completed score</p>
                <p className="font-mono text-3xl font-bold text-slate-900">{average}%</p>
              </div>
              <p className="ml-auto rounded-full bg-white border border-sky-200 px-3 py-1 text-xs font-semibold text-sky-800">{completed.length} completed submission(s)</p>
            </div>
          </Card>
          <Card>
            {submissions.length ? (
              <ul className="divide-y divide-slate-100">
                {submissions.map((submission) => (
                  <li key={submission.id} className="flex flex-wrap items-center gap-3 py-4 px-2 -mx-2 rounded-xl hover:bg-slate-50/80 transition-colors">
                    <div className="min-w-0 flex-1">
                      <p className="font-semibold text-slate-900">{submission.subject} · {submission.chapter || submission.question || 'Chapter not specified'}</p>
                      <p className="mt-1 text-xs text-slate-500">{new Date(submission.created_at).toLocaleString()}</p>
                    </div>
                    <Badge variant={submission.status === 'COMPLETED' ? 'success' : submission.status === 'FAILED' ? 'danger' : 'warning'}>
                      {submission.status}
                    </Badge>
                    {submission.final_marks != null && <span className="rounded-lg bg-blue-50 border border-blue-200/70 px-2.5 py-1 font-mono text-xs font-bold text-blue-700">{submission.final_marks}/{submission.max_marks}</span>}
                    <Link to={`/student/feedback/${submission.id}`}><Button variant="outline" size="sm">Details</Button></Link>
                  </li>
                ))}
              </ul>
            ) : <p className="py-8 text-center text-sm text-slate-500">No submission history is available yet.</p>}
          </Card>
        </>
      )}
    </div>
  );
}

export default PerformanceHistory;
