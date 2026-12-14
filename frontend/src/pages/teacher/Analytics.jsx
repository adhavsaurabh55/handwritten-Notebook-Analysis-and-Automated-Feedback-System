import { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Loader2 } from 'lucide-react';

import { Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';
import { errorMessage, subjectLabel } from '../../utils/format';

function Stat({ label, value, hint, cardClass = '', labelClass = 'text-slate-500' }) {
  return (
    <Card hover className={cardClass}>
      <p className={`text-xs font-semibold uppercase tracking-wider ${labelClass}`}>{label}</p>
      <p className="mt-1.5 font-mono text-3xl font-bold text-slate-900">{value}</p>
      {hint && <p className="mt-1.5 text-xs text-slate-500">{hint}</p>}
    </Card>
  );
}

function Analytics() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    axiosInstance.get('/teacher/analytics')
      .then((response) => { if (active) setData(response.data); })
      .catch((requestError) => { if (active) setError(errorMessage(requestError)); });
    return () => { active = false; };
  }, []);

  if (error) return <Card><p role="alert" className="text-rose-700">{error}</p></Card>;
  if (!data) return <p className="flex items-center gap-2 py-10 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading analytics…</p>;

  const distribution = Object.entries(data.distribution).map(([range, count]) => ({ range: `${range}%`, count }));
  const agreement = data.aiTeacherAgreement;
  return (
    <div className="space-y-6 pb-8">
      <PageHeader title="Class Analytics" description="Score distribution uses the teacher's final marks where a submission has been reviewed." />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Graded submissions" value={data.completedCount} cardClass="bg-sky-50/70 border-sky-200" labelClass="text-sky-700" />
        <Stat label="Class average" value={`${data.average}%`} cardClass="bg-emerald-50/70 border-emerald-200" labelClass="text-emerald-700" />
        <Stat label="Needs teacher review" value={data.needsReview} hint="Low OCR confidence, failed or unreadable" cardClass="bg-amber-50/70 border-amber-200" labelClass="text-amber-800" />
        <Stat label="Teacher-reviewed" value={agreement.reviewedCount} cardClass="bg-indigo-50/70 border-indigo-200" labelClass="text-indigo-700" />
      </div>

      <Card>
        <h2 className="mb-4 font-semibold text-slate-900">Score distribution</h2>
        {data.completedCount ? (
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={distribution}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                <XAxis dataKey="range" stroke="#64748B" fontSize={12} />
                <YAxis allowDecimals={false} stroke="#64748B" fontSize={12} />
                <Tooltip />
                <Bar dataKey="count" name="Submissions" fill="#1D4ED8" radius={[8, 8, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        ) : <p className="py-8 text-center text-sm text-slate-500">No graded submissions yet.</p>}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="mb-4 font-semibold text-slate-900">Average by subject</h2>
          {data.bySubject.length ? (
            <ul className="space-y-4">
              {data.bySubject.map((row) => (
                <li key={row.subject}>
                  <div className="flex justify-between text-sm">
                    <span className="font-semibold text-slate-800">{subjectLabel(row.subject)}</span>
                    <span className="font-mono text-xs text-slate-500">{row.average}% · {row.count} graded</span>
                  </div>
                  <div className="mt-1.5 h-2.5 rounded-full bg-slate-100 overflow-hidden">
                    <div className="h-full rounded-full bg-gradient-to-r from-blue-700 to-teal-500" style={{ width: `${Math.min(100, row.average)}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-slate-500">No data yet.</p>}
        </Card>
        <Card>
          <h2 className="mb-1 font-semibold text-slate-900">AI vs. teacher agreement</h2>
          <p className="mb-4 text-xs text-slate-500">Every time you review a submission, your marks are compared with the AI suggestion. This is the evidence needed to decide whether the grader can be trusted.</p>
          {agreement.reviewedCount ? (
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <div className="rounded-xl bg-slate-50 border border-slate-100 p-3"><dt className="text-xs text-slate-500">Reviewed submissions</dt><dd className="mt-1 font-mono text-xl font-bold text-slate-900">{agreement.reviewedCount}</dd></div>
              <div className="rounded-xl bg-slate-50 border border-slate-100 p-3"><dt className="text-xs text-slate-500">Mean abs. difference</dt><dd className="mt-1 font-mono text-xl font-bold text-slate-900">{agreement.meanAbsoluteErrorPercent}%</dd></div>
              <div className="rounded-xl bg-slate-50 border border-slate-100 p-3"><dt className="text-xs text-slate-500">Exact match</dt><dd className="mt-1 font-mono text-xl font-bold text-teal-700">{agreement.exactMatchPercent}%</dd></div>
              <div className="rounded-xl bg-slate-50 border border-slate-100 p-3"><dt className="text-xs text-slate-500">Within 1 mark</dt><dd className="mt-1 font-mono text-xl font-bold text-blue-700">{agreement.withinOneMarkPercent}%</dd></div>
            </dl>
          ) : <p className="text-sm text-slate-500">No reviewed submissions yet. Open Student Results and confirm or adjust some marks.</p>}
        </Card>
      </div>
    </div>
  );
}

export default Analytics;
