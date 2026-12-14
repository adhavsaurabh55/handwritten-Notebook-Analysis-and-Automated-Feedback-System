import { useEffect, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';

import { Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';
import { downloadBlob, errorMessage } from '../../utils/format';

function Reports() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    let active = true;
    axiosInstance.get('/teacher/reports/summary')
      .then(({ data }) => { if (active) setRows(data.students); })
      .catch((requestError) => { if (active) setError(errorMessage(requestError)); });
    return () => { active = false; };
  }, []);

  const exportCsv = async () => {
    setDownloading(true);
    try {
      await downloadBlob(axiosInstance, '/teacher/reports/export.csv', 'class_report.csv');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="space-y-6 pb-8">
      <PageHeader
        title="Reports"
        description="Per-student summary. The CSV export includes AI marks, teacher marks, OCR confidence and review status for every submission."
        actions={<Button variant="primary" loading={downloading} icon={<Download className="h-4 w-4" />} onClick={exportCsv}>Export CSV</Button>}
      />
      {error && <Card><p role="alert" className="text-sm text-rose-700">{error}</p></Card>}
      <Card padding="none">
        {rows === null ? (
          <p className="flex items-center gap-2 p-6 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Loading…</p>
        ) : rows.length === 0 ? (
          <p className="p-8 text-center text-sm text-slate-500">No submissions yet.</p>
        ) : (
          <div className="overflow-x-auto rounded-2xl">
            <table className="w-full text-left text-sm">
              <thead className="bg-gradient-to-r from-blue-900 via-indigo-800 to-teal-700 text-xs font-semibold uppercase tracking-wider text-white">
                <tr><th className="px-5 py-3.5">Student</th><th className="px-5 py-3.5">Email</th><th className="px-5 py-3.5">Submissions</th><th className="px-5 py-3.5">Graded</th><th className="px-5 py-3.5">Average</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((row) => (
                  <tr key={row.studentId} className="hover:bg-slate-50/70 transition-colors">
                    <td className="px-5 py-3.5 font-semibold text-slate-900">{row.name}</td>
                    <td className="px-5 py-3.5 text-slate-600">{row.email}</td>
                    <td className="px-5 py-3.5 font-mono text-slate-700">{row.submissions}</td>
                    <td className="px-5 py-3.5 font-mono text-slate-700">{row.completed}</td>
                    <td className="px-5 py-3.5 font-mono font-bold text-blue-700">{row.averagePercent == null ? '—' : `${row.averagePercent}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

export default Reports;
