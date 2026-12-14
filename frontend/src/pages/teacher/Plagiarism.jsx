import { useEffect, useState } from 'react';
import { Loader2, ShieldAlert, ShieldCheck } from 'lucide-react';

import { Badge, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';
import { errorMessage } from '../../utils/format';

function Plagiarism() {
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    axiosInstance.get('/teacher/plagiarism')
      .then(({ data }) => { if (active) setReport(data); })
      .catch((requestError) => { if (active) setError(errorMessage(requestError)); });
    return () => { active = false; };
  }, []);

  if (error) return <Card><p role="alert" className="text-rose-700">{error}</p></Card>;
  if (!report) return <p className="flex items-center gap-2 py-10 text-slate-600"><Loader2 className="h-5 w-5 animate-spin text-blue-700" />Comparing answers…</p>;

  return (
    <div className="space-y-6 pb-8">
      <PageHeader title="Similarity Check" description="Different students' answers to the same question are compared. Pairs are flagged only when both the meaning and the wording are nearly identical." />
      <Card className="bg-slate-50/70">
        <p className="text-sm text-slate-700"><span className="font-mono font-semibold">{report.answersCompared}</span> answers compared · flag threshold <span className="font-mono font-semibold">{Math.round(report.threshold * 100)}%</span> similarity and <span className="font-mono font-semibold">60%</span> shared wording.</p>
      </Card>
      {report.findings.length === 0 ? (
        <Card>
          <div className="flex items-center gap-3 py-6 text-teal-700"><ShieldCheck className="h-6 w-6" /><p className="font-semibold">No suspiciously similar answers found.</p></div>
        </Card>
      ) : report.findings.map((finding, index) => (
        <Card key={index}>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
            <p className="flex items-center gap-2 font-semibold text-slate-900"><ShieldAlert className="h-5 w-5 text-rose-600" />{finding.student_a} ↔ {finding.student_b}</p>
            <div className="flex flex-wrap gap-2">
              <Badge variant={finding.risk === 'HIGH_RISK' ? 'danger' : 'warning'}>{finding.risk === 'HIGH_RISK' ? 'High risk' : 'Suspicious'}</Badge>
              <Badge variant="gray">{finding.similarity}% similar · {finding.word_overlap}% same words</Badge>
            </div>
          </div>
          <p className="mt-3 text-xs font-semibold uppercase tracking-wider text-slate-500 capitalize">{finding.subject} · {finding.question}</p>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {[[finding.student_a, finding.answer_a], [finding.student_b, finding.answer_b]].map(([name, text]) => (
              <div key={name + text} className="rounded-xl border border-slate-200/80 bg-slate-50 p-3.5"><p className="text-xs font-bold text-slate-600">{name}</p><p className="mt-1.5 whitespace-pre-wrap text-sm text-slate-800">{text}</p></div>
            ))}
          </div>
        </Card>
      ))}
      <p className="text-xs text-slate-500">A flag is a prompt to look closer, not proof of copying: students who learn from the same textbook sentence can write very similar answers.</p>
    </div>
  );
}

export default Plagiarism;
