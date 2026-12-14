import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, FileText, Loader2, Upload } from 'lucide-react';

import { Badge, Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';

function StudentDashboard() {
  const [dashboard, setDashboard] = useState(null);
  const [submissions, setSubmissions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    Promise.all([
      axiosInstance.get('/student/dashboard'),
      axiosInstance.get('/student/marks'),
    ])
      .then(([dashboardResponse, submissionsResponse]) => {
        if (!active) return;
        setDashboard(dashboardResponse.data);
        setSubmissions(submissionsResponse.data);
      })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.detail || requestError.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  return (
    <div className="space-y-6 pb-8">
      <PageHeader
        title="Student Dashboard"
        description="Track submitted answer PDFs and review syllabus-grounded feedback."
        actions={<Link to="/student/upload"><Button variant="primary"><Upload className="h-4 w-4" />Upload answer PDF</Button></Link>}
      />
      {error && <Card><p role="alert" className="text-sm text-rose-700">{error}</p></Card>}
      {loading ? (
        <p className="flex items-center gap-2 py-8 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading your submissions…</p>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Card hover className="bg-sky-50/70 border-sky-200">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wider text-sky-700">PDF submissions</p>
                  <p className="mt-1.5 font-mono text-3xl font-bold text-slate-900">{dashboard?.totalSubmissions ?? 0}</p>
                </div>
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-sky-600 text-white shadow-xs">
                  <FileText className="h-5 w-5" />
                </div>
              </div>
            </Card>
            <Card hover className="bg-emerald-50/70 border-emerald-200">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wider text-emerald-700">Average score</p>
                  <p className="mt-1.5 font-mono text-3xl font-bold text-emerald-800">{dashboard?.averageScore ?? 0}%</p>
                </div>
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-600 text-white shadow-xs">
                  <BookOpen className="h-5 w-5" />
                </div>
              </div>
            </Card>
            <Card hover className="bg-amber-50/70 border-amber-200">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wider text-amber-800">Pending or review required</p>
                  <p className="mt-1.5 font-mono text-3xl font-bold text-amber-900">{dashboard?.pendingReviews ?? 0}</p>
                </div>
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-500 text-white shadow-xs">
                  <Upload className="h-5 w-5" />
                </div>
              </div>
            </Card>
          </div>

          <Card>
            <div className="mb-4 flex items-center justify-between border-b border-slate-100 pb-3">
              <h2 className="font-semibold text-slate-900">Recent submissions</h2>
              <Link to="/student/results" className="text-sm font-semibold text-blue-700 hover:text-blue-800 hover:underline">View all</Link>
            </div>
            {submissions.length ? (
              <ul className="divide-y divide-slate-100">
                {submissions.slice(0, 5).map((submission) => (
                  <li key={submission.id} className="flex flex-wrap items-center gap-3 py-3.5 px-2 -mx-2 rounded-xl hover:bg-slate-50/80 transition-colors">
                    <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-700 border border-blue-100">
                      <BookOpen className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-slate-900">
                        {submission.subject} · {submission.chapter || submission.question || 'Chapter not specified'}
                      </p>
                      <p className="text-xs text-slate-500">{new Date(submission.created_at).toLocaleString()}</p>
                    </div>
                    <Badge variant={submission.status === 'COMPLETED' ? 'success' : submission.status === 'FAILED' ? 'danger' : 'warning'}>
                      {submission.status}
                    </Badge>
                    {submission.final_marks != null && (
                      <span className="rounded-lg bg-blue-50 border border-blue-200/70 px-2.5 py-1 font-mono text-xs font-bold text-blue-700">
                        {submission.final_marks}/{submission.max_marks}
                      </span>
                    )}
                    <Link to={`/student/feedback/${submission.id}`} aria-label={`View submission ${submission.id}`} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-blue-700 transition-colors">
                      <FileText className="h-4 w-4" />
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="py-8 text-center text-sm text-slate-500">Your real submissions and marks will appear here after upload.</p>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

export default StudentDashboard;
