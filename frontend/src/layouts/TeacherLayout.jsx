import { useContext, useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import { BarChart3, BookOpen, BookOpenCheck, ClipboardCheck, FileSpreadsheet, LayoutDashboard, LogOut, Menu, ShieldAlert, Sparkles, X } from 'lucide-react';

import { AuthContext } from '../context/auth-context';

const NAV_ITEMS = [
  { label: 'Dashboard', path: '/teacher', icon: LayoutDashboard, exact: true },
  { label: 'Student Results', path: '/teacher/student-results', icon: ClipboardCheck },
  { label: 'Syllabus Knowledge', path: '/teacher/bulk-upload', icon: BookOpen },
  { label: 'Quick Check', path: '/teacher/quick-check', icon: Sparkles },
  { label: 'Analytics', path: '/teacher/analytics', icon: BarChart3 },
  { label: 'Similarity Check', path: '/teacher/plagiarism', icon: ShieldAlert },
  { label: 'Reports', path: '/teacher/reports', icon: FileSpreadsheet },
];

function TeacherLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const { user, logout } = useContext(AuthContext);
  const navigate = useNavigate();

  const signOut = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="flex min-h-screen bg-gradient-to-br from-slate-50 via-indigo-50/25 to-emerald-50/30">
      {sidebarOpen && <button type="button" aria-label="Close navigation" className="fixed inset-0 z-20 bg-slate-950/60 backdrop-blur-xs lg:hidden" onClick={() => setSidebarOpen(false)} />}
      <aside className={`fixed inset-y-0 left-0 z-30 flex w-64 flex-col bg-gradient-to-b from-blue-950 via-indigo-950 to-teal-950 text-blue-100 transition-transform lg:relative lg:translate-x-0 ${sidebarOpen ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex h-16 items-center justify-between border-b border-white/10 px-5">
          <Link to="/teacher" className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-400 to-sky-400 text-slate-950 shadow-sm">
              <BookOpenCheck className="h-4.5 w-4.5" />
            </div>
            <div className="min-w-0">
              <span className="block text-xs font-bold leading-tight text-white">Handwritten Notebook Analysis</span>
              <span className="block text-[9px] font-semibold uppercase tracking-wider text-emerald-300">Automated Feedback · Faculty</span>
            </div>
          </Link>
          <button type="button" className="rounded-lg p-1 text-blue-200 hover:text-white lg:hidden" onClick={() => setSidebarOpen(false)} aria-label="Close sidebar"><X className="h-5 w-5" /></button>
        </div>
        <nav className="mt-5 flex-1 space-y-1.5 px-3">
          {NAV_ITEMS.map(({ label, path, icon: Icon, exact }) => (
            <NavLink key={path} to={path} end={exact} onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                `group flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition-all ${
                  isActive
                    ? 'bg-gradient-to-r from-emerald-500/25 to-sky-500/20 text-white border-l-4 border-l-emerald-400 shadow-xs'
                    : 'text-blue-200/80 hover:bg-white/10 hover:text-white'
                }`
              }>
              {({ isActive }) => (
                <>
                  <Icon className={`h-4 w-4 flex-shrink-0 ${isActive ? 'text-emerald-300' : 'text-teal-300/70 group-hover:text-teal-200'}`} />
                  <span className="truncate">{label}</span>
                </>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-white/10 p-3">
          <button type="button" onClick={signOut} className="flex w-full items-center gap-3 rounded-xl px-4 py-2.5 text-sm font-medium text-rose-300 hover:bg-rose-500/15 hover:text-rose-200 transition-colors">
            <LogOut className="h-4 w-4" />Sign out
          </button>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-16 items-center justify-between border-b border-slate-200/80 bg-white/90 backdrop-blur-md px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <button type="button" className="rounded-xl p-2 text-slate-500 hover:bg-slate-100 lg:hidden" onClick={() => setSidebarOpen(true)} aria-label="Open sidebar"><Menu className="h-5 w-5" /></button>
            <span className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700">
              <ClipboardCheck className="h-3.5 w-3.5" /> Faculty Review Console
            </span>
          </div>
          <div className="flex items-center gap-3 rounded-full border border-slate-200 bg-white py-1 pl-3 pr-1.5 shadow-xs">
            <span className="text-xs font-semibold text-slate-700">{user?.name || 'Teacher'}</span>
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-emerald-600 to-blue-700 text-xs font-bold text-white">{user?.name?.slice(0, 1)?.toUpperCase() || 'T'}</div>
          </div>
        </header>
        <main className="flex-1 overflow-auto p-4 sm:p-6 lg:p-8">
          <div className="mx-auto max-w-6xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}

export default TeacherLayout;
