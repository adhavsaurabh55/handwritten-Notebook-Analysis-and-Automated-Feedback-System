import { Link } from 'react-router-dom';
import {
  ArrowRight,
  BookOpen,
  Calculator,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  GraduationCap,
  Leaf,
  Languages,
  ScanText,
  Upload,
} from 'lucide-react';

const MODULES = [
  {
    icon: ScanText,
    title: 'Handwriting & PDF OCR',
    description:
      'Reads digital PDF text layers directly and processes scanned handwritten pages line-by-line with OpenCV and TrOCR.',
    cardClass: 'bg-sky-50/80 border-sky-200 hover:border-sky-300',
    iconClass: 'bg-sky-600 text-white',
    tag: 'OCR Pipeline',
    tagClass: 'text-sky-700 bg-sky-100',
  },
  {
    icon: BookOpen,
    title: 'Syllabus-Grounded Retrieval',
    description:
      'Searches 62 indexed NCERT chapters across English, Mathematics, and EVS using FAISS to find relevant textbook evidence.',
    cardClass: 'bg-emerald-50/80 border-emerald-200 hover:border-emerald-300',
    iconClass: 'bg-emerald-600 text-white',
    tag: 'FAISS RAG',
    tagClass: 'text-emerald-700 bg-emerald-100',
  },
  {
    icon: FileCheck2,
    title: 'Rubric Grading & Override',
    description:
      'Produces step-wise marks, missing-concept lists, and feedback with full teacher review, override, and CSV export controls.',
    cardClass: 'bg-amber-50/80 border-amber-200 hover:border-amber-300',
    iconClass: 'bg-amber-500 text-white',
    tag: 'Teacher Review',
    tagClass: 'text-amber-800 bg-amber-100',
  },
];

const WORKFLOW_STEPS = [
  {
    number: '1',
    title: 'Upload Answer PDF',
    description: 'Submit typed or handwritten answer sheets, or test answers in Quick Check.',
    badgeClass: 'bg-blue-600 text-white',
    borderClass: 'border-b-4 border-b-blue-600',
  },
  {
    number: '2',
    title: 'OCR Extraction',
    description: 'Extracts text and line confidence scores, flagging unclear handwriting.',
    badgeClass: 'bg-violet-600 text-white',
    borderClass: 'border-b-4 border-b-violet-600',
  },
  {
    number: '3',
    title: 'Syllabus Matching',
    description: 'Retrieves chapter passages and derives the marking scheme automatically.',
    badgeClass: 'bg-teal-600 text-white',
    borderClass: 'border-b-4 border-b-teal-600',
  },
  {
    number: '4',
    title: 'Feedback & Review',
    description: 'Displays justified marks and page citations for teacher confirmation.',
    badgeClass: 'bg-amber-500 text-white',
    borderClass: 'border-b-4 border-b-amber-500',
  },
];

const SUBJECT_CARDS = [
  {
    icon: Languages,
    name: 'English',
    chapters: '11 Indexed Chapters',
    detail: 'Comprehension, grammar, and literature rubric evaluation.',
    style: 'from-indigo-600 to-blue-600',
  },
  {
    icon: Calculator,
    name: 'Mathematics',
    chapters: '16 Indexed Chapters',
    detail: 'Step-wise arithmetic and problem-solving checks.',
    style: 'from-rose-500 to-orange-500',
  },
  {
    icon: Leaf,
    name: 'Environmental Studies (EVS)',
    chapters: '35 Indexed Chapters',
    detail: 'Concept matching grounded in NCERT EVS textbook passages.',
    style: 'from-emerald-600 to-teal-600',
  },
];

function Landing() {
  return (
    <div className="bg-white text-slate-900">
      {/* ───── COLOURFUL UNIVERSITY PORTAL HERO ───── */}
      <section className="bg-gradient-to-br from-blue-900 via-indigo-800 to-teal-700 text-white">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-14 lg:py-20">
          <div className="grid lg:grid-cols-12 gap-10 lg:gap-12 items-center">
            {/* Left: Title & Primary Auth Actions */}
            <div className="lg:col-span-7">
              <h1 className="text-3xl sm:text-4xl lg:text-[2.65rem] font-bold tracking-tight text-white leading-[1.15]">
                Handwritten Notebook Analysis and Automated Feedback System
              </h1>

              <div className="mt-8 flex flex-wrap items-center gap-3.5">
                <Link
                  to="/login"
                  className="inline-flex items-center gap-2 px-6 py-3 bg-amber-400 text-slate-950 text-sm font-bold rounded-xl hover:bg-amber-300 transition-colors shadow-md shadow-slate-950/20"
                >
                  Sign In to Portal
                  <ArrowRight className="h-4 w-4" />
                </Link>
                <Link
                  to="/register"
                  className="inline-flex items-center gap-2 px-6 py-3 bg-white/15 border border-white/30 text-white text-sm font-semibold rounded-xl hover:bg-white/25 transition-colors"
                >
                  Register Account
                </Link>
              </div>

              {/* Clean Subject / Scope Strip */}
              <div className="mt-9 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs font-medium text-blue-100 border-t border-white/20 pt-5">
                <span className="flex items-center gap-1.5">
                  <CheckCircle2 className="h-4 w-4 text-emerald-300" /> 62 Indexed Syllabus PDFs
                </span>
                <span className="flex items-center gap-1.5">
                  <CheckCircle2 className="h-4 w-4 text-amber-300" /> English · Mathematics · EVS
                </span>
                <span className="flex items-center gap-1.5">
                  <CheckCircle2 className="h-4 w-4 text-sky-300" /> Teacher Mark Override
                </span>
              </div>
            </div>

            {/* Right: Student & Teacher Portal Access Cards */}
            <div className="lg:col-span-5 space-y-4">
              <div className="rounded-2xl border-t-4 border-t-sky-500 bg-white text-slate-900 p-6 shadow-xl shadow-slate-950/15">
                <div className="flex items-start gap-4">
                  <div className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-xl bg-sky-600 text-white">
                    <GraduationCap className="h-5 w-5" />
                  </div>
                  <div className="flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <h2 className="text-base font-bold text-slate-900">Student Portal</h2>
                      <span className="rounded-full bg-sky-100 px-2.5 py-0.5 text-[11px] font-semibold text-sky-700">Student</span>
                    </div>
                    <p className="mt-1 text-sm text-slate-600">
                      Upload answer PDFs, run Quick Check, and inspect detailed rubric feedback with textbook references.
                    </p>
                    <div className="mt-4 flex items-center gap-4 text-xs font-semibold">
                      <Link to="/login" className="text-sky-700 hover:text-sky-800 inline-flex items-center gap-1">
                        Student Sign In <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                      <Link to="/register" className="text-slate-600 hover:text-slate-900">
                        Create Student Account
                      </Link>
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border-t-4 border-t-emerald-500 bg-white text-slate-900 p-6 shadow-xl shadow-slate-950/15">
                <div className="flex items-start gap-4">
                  <div className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-xl bg-emerald-600 text-white">
                    <ClipboardCheck className="h-5 w-5" />
                  </div>
                  <div className="flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <h2 className="text-base font-bold text-slate-900">Teacher Portal</h2>
                      <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">Faculty</span>
                    </div>
                    <p className="mt-1 text-sm text-slate-600">
                      Review student submissions, manage syllabus PDFs, inspect similarity alerts, and export class CSV reports.
                    </p>
                    <div className="mt-4 flex items-center gap-4 text-xs font-semibold">
                      <Link to="/login" className="text-emerald-700 hover:text-emerald-800 inline-flex items-center gap-1">
                        Teacher Sign In <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                      <Link to="/register" className="text-slate-600 hover:text-slate-900">
                        Register Faculty
                      </Link>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ───── COLOURFUL CORE SYSTEM MODULES ───── */}
      <section className="py-14 lg:py-16 bg-white">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl mb-10">
            <span className="inline-block rounded-full bg-indigo-50 border border-indigo-200 px-3 py-0.5 text-xs font-semibold text-indigo-700 mb-2">
              System Modules
            </span>
            <h2 className="text-2xl font-bold tracking-tight text-slate-900">Core System Capabilities</h2>
            <p className="mt-1.5 text-sm text-slate-600">
              Built to assist teachers and students with consistent, evidence-backed answer evaluation.
            </p>
          </div>

          <div className="grid gap-6 md:grid-cols-3">
            {MODULES.map(({ icon: Icon, title, description, cardClass, iconClass, tag, tagClass }) => (
              <div
                key={title}
                className={`rounded-2xl border p-6 shadow-xs hover:shadow-md transition-all ${cardClass}`}
              >
                <div className="flex items-center justify-between mb-4">
                  <div className={`flex h-11 w-11 items-center justify-center rounded-xl shadow-xs ${iconClass}`}>
                    <Icon className="h-5 w-5" />
                  </div>
                  <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${tagClass}`}>
                    {tag}
                  </span>
                </div>
                <h3 className="text-base font-bold text-slate-900">{title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-600">{description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ───── 4-STEP WORKFLOW ───── */}
      <section id="workflow" className="py-14 lg:py-16 bg-gradient-to-b from-slate-50 to-blue-50/40 border-y border-slate-200/80">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl mb-10">
            <span className="inline-block rounded-full bg-teal-50 border border-teal-200 px-3 py-0.5 text-xs font-semibold text-teal-700 mb-2">
              Workflow
            </span>
            <h2 className="text-2xl font-bold tracking-tight text-slate-900">How Evaluation Works</h2>
            <p className="mt-1.5 text-sm text-slate-600">
              End-to-end processing from answer sheet upload to verified marks.
            </p>
          </div>

          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {WORKFLOW_STEPS.map((step) => (
              <div key={step.number} className={`rounded-2xl border border-slate-200 bg-white p-5 shadow-sm ${step.borderClass}`}>
                <div className={`flex h-8 w-8 items-center justify-center rounded-lg text-xs font-bold mb-4 ${step.badgeClass}`}>
                  {step.number}
                </div>
                <h3 className="text-sm font-bold text-slate-900">{step.title}</h3>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{step.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ───── SUBJECT COVERAGE ───── */}
      <section className="py-14 bg-white">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl mb-8">
            <h2 className="text-2xl font-bold tracking-tight text-slate-900">Supported Subjects</h2>
            <p className="mt-1 text-sm text-slate-600">
              Pre-indexed NCERT chapter knowledge bases ready for retrieval and grading.
            </p>
          </div>

          <div className="grid gap-5 md:grid-cols-3 mb-12">
            {SUBJECT_CARDS.map(({ icon: Icon, name, chapters, detail, style }) => (
              <div key={name} className={`rounded-2xl bg-gradient-to-br ${style} p-6 text-white shadow-sm`}>
                <div className="flex items-center justify-between mb-4">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/20">
                    <Icon className="h-5 w-5 text-white" />
                  </div>
                  <span className="rounded-full bg-white/20 px-3 py-0.5 text-xs font-semibold">
                    {chapters}
                  </span>
                </div>
                <h3 className="text-lg font-bold">{name}</h3>
                <p className="mt-1.5 text-xs leading-relaxed text-white/90">{detail}</p>
              </div>
            ))}
          </div>

          {/* Portal Callout */}
          <div className="rounded-2xl bg-gradient-to-r from-indigo-700 via-blue-700 to-teal-600 px-6 py-9 sm:px-10 sm:py-11 text-white flex flex-col md:flex-row md:items-center md:justify-between gap-6 shadow-lg shadow-blue-900/15">
            <div>
              <h2 className="text-xl sm:text-2xl font-bold tracking-tight">
                Access the Evaluation Portal
              </h2>
              <p className="mt-1.5 text-sm text-blue-100 max-w-xl">
                Use the built-in Student or Teacher demo login on the Sign In page, or register a new account to test PDF grading.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3 flex-shrink-0">
              <Link
                to="/login"
                className="inline-flex items-center gap-2 px-5 py-2.5 bg-amber-400 text-slate-950 text-sm font-bold rounded-xl hover:bg-amber-300 transition-colors"
              >
                <Upload className="h-4 w-4" />
                Sign In
              </Link>
              <Link
                to="/register"
                className="inline-flex items-center gap-2 px-5 py-2.5 bg-white/15 border border-white/30 text-white text-sm font-semibold rounded-xl hover:bg-white/25 transition-colors"
              >
                Register
              </Link>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}

export default Landing;

