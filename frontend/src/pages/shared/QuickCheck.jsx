import { useState } from 'react';
import { AlertTriangle, BookOpen, Loader2, Sparkles } from 'lucide-react';

import { Button, Card, PageHeader } from '../../components/common';
import axiosInstance from '../../services/axios';
import ModelSelector from '../../components/ModelSelector';
import { MARK_OPTIONS, errorMessage, graderLabel } from '../../utils/format';

const SUBJECTS = [
  { id: 'auto', label: 'Auto-detect from the question' },
  { id: 'english', label: 'English' },
  { id: 'maths', label: 'Mathematics' },
  { id: 'evs', label: 'Environmental Studies (EVS)' },
];

const EXAMPLES = [
  { subject: 'english', chapter: "Papa's Spectacles", question: 'What is Papa searching for?', answer: 'Papa is searching for his spectacles.', marks: 1 },
  { subject: 'english', chapter: "Papa's Spectacles", question: 'What is Papa searching for?', answer: 'Papa is searching for his goat in the garden.' },
  { subject: 'evs', chapter: 'Super Senses', question: 'How do dogs use their sense of smell?', answer: 'Dogs have a very strong sense of smell. They use it to find food and to know about things around them.' },
  { subject: 'maths', chapter: '', question: 'What is 20 / 4?', answer: '20 / 4 = 6', marks: 2 },
  { subject: 'english', chapter: "Papa's Spectacles", question: 'Describe where Papa searched for his spectacles.', answer: 'Papa looked inside his pockets, under his chair and near the window.', marks: 3 },
];

function Points({ title, items, className }) {
  if (!items?.length) return null;
  return (
    <div>
      <h4 className={`text-sm font-semibold ${className}`}>{title}</h4>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-gray-700">{items.map((item, index) => <li key={index}>{item}</li>)}</ul>
    </div>
  );
}

/** Grade typed text directly (no PDF / OCR) - the fastest way to try the grader. */
function QuickCheck() {
  const [form, setForm] = useState({ subject: 'auto', chapter: '', question: '', answer: '', model: 'auto', maxMarks: 5, reference: '' });
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));

  const submit = async (event) => {
    event.preventDefault();
    setError('');
    setResult(null);
    setLoading(true);
    try {
      const { data } = await axiosInstance.post('/evaluate', {
        student_answer: form.answer, question: form.question, subject: form.subject, chapter: form.chapter,
        model: form.model, max_marks: Number(form.maxMarks), reference_answer: form.reference.trim() || null,
      });
      setResult(data);
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setLoading(false);
    }
  };

  const answer = result?.answers?.[0];
  return (
    <div className="space-y-6 pb-8">
      <PageHeader title="Quick Check" description="Type a question and an answer to see syllabus-grounded grading instantly (no PDF needed)." />
      <Card className="border-t-4 border-t-indigo-600">
        <div className="mb-5 flex flex-wrap items-center gap-2 border-b border-slate-100 pb-4">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-400 mr-1">Try an example:</span>
          {EXAMPLES.map((example, index) => (
            <button key={index} type="button" onClick={() => setForm((current) => ({ ...current, subject: example.subject, chapter: example.chapter, question: example.question, answer: example.answer, maxMarks: example.marks || 5, reference: '' }))}
              className="rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 transition-colors">
              {example.subject}: {example.answer.slice(0, 28)}…
            </button>
          ))}
        </div>
        <form onSubmit={submit} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-slate-700">Subject
              <select value={form.subject} onChange={set('subject')} className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20">
                {SUBJECTS.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-slate-700">Chapter (optional)
              <input value={form.chapter} onChange={set('chapter')} placeholder="e.g. Super Senses" className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20" />
            </label>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <ModelSelector value={form.model} onChange={(value) => setForm((current) => ({ ...current, model: value }))} />
            <label className="block text-sm font-medium text-slate-700">Maximum marks
              <select aria-label="Maximum marks" value={form.maxMarks} onChange={set('maxMarks')} className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20">
                {MARK_OPTIONS.map((value) => <option key={value} value={value}>{value} mark{value === 1 ? '' : 's'}</option>)}
              </select>
            </label>
          </div>
          <label className="block text-sm font-medium text-slate-700">Question
            <input required value={form.question} onChange={set('question')} className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20" />
          </label>
          <label className="block text-sm font-medium text-slate-700">Student answer
            <textarea value={form.answer} onChange={set('answer')} rows={4} className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20" />
          </label>
          <label className="block text-sm font-medium text-slate-700">Expected answer (optional — leave empty to derive it from the syllabus)
            <textarea value={form.reference} onChange={set('reference')} rows={2} className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20" />
          </label>
          {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-700">{error}</p>}
          <Button type="submit" variant="primary" size="lg" loading={loading}>Grade this answer</Button>
        </form>
      </Card>

      {loading && <p className="flex items-center gap-2 text-sm text-slate-600"><Loader2 className="h-4 w-4 animate-spin text-blue-700" />Retrieving syllabus evidence and grading… (the first request builds the index and can take a little longer)</p>}

      {answer && (
        <Card className="border-t-4 border-t-emerald-500">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-blue-700">{answer.conceptual_understanding} · {graderLabel(answer.grader)}</p>
              <h3 className="mt-1 text-lg font-bold text-slate-900">{answer.question}</h3>
            </div>
            <p className="rounded-2xl bg-gradient-to-br from-blue-700 to-indigo-700 px-4 py-2 font-mono text-2xl font-bold text-white shadow-xs">{answer.marks_obtained} / {answer.maximum_marks}</p>
          </div>
          <div className="mt-5 grid gap-4 md:grid-cols-2">
            <Points title="Correct concepts" items={answer.correct_points} className="text-emerald-700" />
            <Points title="Missing concepts" items={answer.missing_points} className="text-amber-700" />
            <Points title="Incorrect / unsupported" items={answer.incorrect_points} className="text-rose-700" />
            <Points title="Suggestions" items={answer.suggestions} className="text-blue-700" />
          </div>
          {result.identified && (
            <p className="mt-4 text-xs text-slate-500">Auto-detected: <strong className="text-slate-800">{result.subject}</strong> · {result.chapter} (evidence strength {Math.round((answer.evidence_confidence ?? 0) * 100)}%)</p>
          )}
          {answer.justification && (
            <div className="mt-4 rounded-xl border border-slate-200/80 bg-slate-50 p-4">
              <h4 className="text-sm font-semibold text-slate-900">Why these marks?</h4>
              <p className="mt-1 text-sm leading-relaxed text-slate-700">{answer.justification}</p>
            </div>
          )}
          {answer.marking_scheme?.length > 0 && (
            <details className="mt-4 rounded-xl border border-slate-200/80 p-4">
              <summary className="cursor-pointer text-sm font-semibold text-slate-800">Expected answer and marking scheme</summary>
              <p className="mt-2 text-sm text-slate-700">{answer.reference_answer}</p>
              <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm text-slate-600">
                {answer.marking_scheme.map((item, i) => <li key={i}>{item.point} <span className="font-mono text-xs text-slate-400">({item.marks})</span></li>)}
              </ol>
            </details>
          )}
          {answer.low_evidence && <p role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">Weak syllabus evidence: a teacher should check this mark.</p>}
          <div className="mt-4 rounded-xl border border-teal-200/80 bg-teal-50/60 p-4">
            <p className="flex items-center gap-2 text-sm font-semibold text-teal-900"><Sparkles className="h-4 w-4 text-teal-700" />Feedback</p>
            <p className="mt-1 text-sm leading-relaxed text-slate-700">{answer.teacher_feedback}</p>
          </div>
          <div className="mt-4">
            <p className="flex items-center gap-2 text-sm font-semibold text-slate-800"><BookOpen className="h-4 w-4 text-blue-700" />Syllabus evidence</p>
            <ul className="mt-1.5 space-y-1 text-sm text-slate-600">
              {answer.syllabus_references.map((reference, index) => (
                <li key={index}>{reference.chapter} · {reference.topic} · page {reference.page} · <span className="font-mono text-xs text-slate-500">{reference.source_pdf}</span></li>
              ))}
            </ul>
          </div>
          <p className="mt-4 flex items-start gap-2 text-xs text-slate-500"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 text-amber-600" />AI-suggested mark. A teacher should confirm it before it is used for assessment.</p>
        </Card>
      )}
    </div>
  );
}

export default QuickCheck;
