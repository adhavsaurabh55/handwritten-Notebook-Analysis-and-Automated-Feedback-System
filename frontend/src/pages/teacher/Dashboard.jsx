import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, FileText, Loader2, Users } from 'lucide-react';

import { Badge, Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';
import SystemStatus from '../../components/SystemStatus';
import { errorMessage, statusLabel, statusVariant } from '../../utils/format';

function TeacherDashboard() {
  const [dashboard, setDashboard] = useState(null);
  const [submissions, setSubmissions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    Promise.all([
      axiosInstance.get('/teacher/dashboard'),
      axiosInstance.get('/teacher/class-results'),
    ])
      .then(([dashboardResponse, submissionsResponse]) => {
        if (!active) return;
        setDashboard(dashboardResponse.data.classStats);
        setSubmissions(submissionsResponse.data);
      })
      .catch((requestError) => {
        if (active) setError(errorMessage(requestError));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  const stats = dashboard ? [
    { label: 'Students', value: dashboard.totalStudents, icon: Users },
    { label: 'Submissions', value: dashboard.totalSubmissions, icon: FileText },
    { label: 'Average score', value: `${dashboard.averageScore}%`, icon: BookOpen },
    { label: 'Needs attention', value: dashboard.pendingReviews, icon: Loader2 },
  ] : [];

  return (
    <div className="space-y-6 pb-8">
      <PageHeader
        title="Teacher Dashboard"
        description="Review real student submissions and manage the subject-wise syllabus index."
        actions={<Link to="/teacher/bulk-upload"><Button variant="primary">Manage syllabus</Button></Link>}
      />
      {error && <Card><p role="alert" className="text-sm text-rose-700">{error}</p></Card>}
      <SystemStatus />
      {loading ? (
        <p className="flex items-center gap-2 py-8 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading classroom data…</p>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {stats.map(({ label, value, icon: Icon }, index) => {
              const cardThemes = [
                { card: 'bg-sky-50/70 border-sky-200', text: 'text-sky-700', icon: 'bg-sky-600 text-white' },
                { card: 'bg-indigo-50/70 border-indigo-200', text: 'text-indigo-700', icon: 'bg-indigo-600 text-white' },
                { card: 'bg-emerald-50/70 border-emerald-200', text: 'text-emerald-700', icon: 'bg-emerald-600 text-white' },
                { card: 'bg-amber-50/70 border-amber-200', text: 'text-amber-800', icon: 'bg-amber-500 text-white' },
              ][index % 4];
              return (
                <Card key={label} hover className={cardThemes.card}>
                  <div className="flex items-center justify-between">
                    <div>
                      <p className={`text-xs font-semibold uppercase tracking-wider ${cardThemes.text}`}>{label}</p>
                      <p className="mt-1.5 font-mono text-3xl font-bold text-slate-900">{value ?? 0}</p>
                    </div>
                    <div className={`flex h-11 w-11 items-center justify-center rounded-xl shadow-xs ${cardThemes.icon}`}>
                      <Icon className="h-5 w-5" />
                    </div>
                  </div>
                </Card>
              );
            })}
          </div>

          <Card>
            <div className="mb-4 flex items-center justify-between border-b border-slate-100 pb-3">
              <h2 className="font-semibold text-slate-900">Recent submissions</h2>
              <Link to="/teacher/student-results" className="text-sm font-semibold text-blue-700 hover:text-blue-800 hover:underline">View all</Link>
            </div>
            {submissions.length ? (
              <ul className="divide-y divide-slate-100">
                {submissions.slice(0, 8).map((submission) => (
                  <li key={submission.id} className="flex flex-wrap items-center gap-3 py-3.5 px-2 -mx-2 rounded-xl hover:bg-slate-50/80 transition-colors">
                    <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-700 border border-blue-100">
                      <FileText className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-slate-900">
                        {submission.subject} · {submission.chapter || submission.question || 'Chapter not specified'}
                      </p>
                      <p className="text-xs text-slate-500">{submission.student_name || `Student #${submission.student_id}`} · {new Date(submission.created_at).toLocaleString()}</p>
                    </div>
                    <Badge variant={statusVariant(submission.status)}>{statusLabel(submission.status)}</Badge>
                    {submission.final_marks != null && (
                      <span className="rounded-lg bg-blue-50 border border-blue-200/70 px-2.5 py-1 font-mono text-xs font-bold text-blue-700">
                        {submission.final_marks}/{submission.max_marks}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="py-8 text-center text-sm text-slate-500">No student submissions have been recorded.</p>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

export default TeacherDashboard;
