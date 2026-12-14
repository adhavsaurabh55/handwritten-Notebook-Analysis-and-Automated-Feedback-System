import { useContext, useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import { BarChart3, BookOpenCheck, FileText, GraduationCap, LayoutDashboard, LogOut, Menu, Sparkles, Upload, User, UserCircle, X } from 'lucide-react';

import { AuthContext } from '../context/auth-context';

const NAV_ITEMS = [
  { label: 'Dashboard', path: '/student', icon: LayoutDashboard, exact: true },
  { label: 'Upload Answer PDF', path: '/student/upload', icon: Upload },
  { label: 'Quick Check (typed)', path: '/student/quick-check', icon: Sparkles },
  { label: 'Results', path: '/student/results', icon: FileText },
  { label: 'Performance History', path: '/student/performance', icon: BarChart3 },
  { label: 'Profile', path: '/student/profile', icon: UserCircle },
];

function AvatarMenu() {
  const { user, logout } = useContext(AuthContext);
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const menuRef = useRef(null);
  const initials = (user?.name || 'Student')
    .split(' ')
    .map((part) => part[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);

  useEffect(() => {
    if (!open) return undefined;
    const closeOnOutsideClick = (event) => {
      if (menuRef.current && !menuRef.current.contains(event.target)) setOpen(false);
    };
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', closeOnOutsideClick);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('mousedown', closeOnOutsideClick);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, [open]);

  const signOut = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <div ref={menuRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-label="Open account menu"
        aria-expanded={open}
        className="flex items-center gap-2.5 rounded-full border border-slate-200 bg-white py-1 pl-1 pr-3 shadow-xs transition-all hover:border-slate-300"
      >
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-blue-700 to-teal-600 text-xs font-bold text-white">
          {initials}
        </span>
        <span className="hidden sm:block text-xs font-semibold text-slate-700 max-w-[120px] truncate">{user?.name || 'Student'}</span>
      </button>
      {open && (
        <div className="absolute right-0 z-50 mt-2 w-60 rounded-2xl border border-slate-200/80 bg-white p-2 shadow-xl shadow-slate-900/10">
          <div className="border-b border-slate-100 px-3 py-2.5 mb-1">
            <p className="truncate text-sm font-semibold text-slate-900">{user?.name || 'Student'}</p>
            <p className="truncate text-xs text-slate-500">{user?.email}</p>
          </div>
          <Link to="/student/profile" onClick={() => setOpen(false)} className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-slate-700 hover:bg-slate-50">
            <User className="h-4 w-4 text-slate-500" />Profile
          </Link>
          <button type="button" onClick={signOut} className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-left text-sm font-medium text-rose-600 hover:bg-rose-50">
            <LogOut className="h-4 w-4" />Sign out
          </button>
        </div>
      )}
    </div>
  );
}

function StudentLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  return (
    <div className="flex min-h-screen bg-gradient-to-br from-slate-50 via-blue-50/30 to-teal-50/30">
      {sidebarOpen && <button type="button" aria-label="Close navigation" className="fixed inset-0 z-20 bg-slate-950/60 backdrop-blur-xs lg:hidden" onClick={() => setSidebarOpen(false)} />}
      <aside className={`fixed inset-y-0 left-0 z-30 flex w-64 flex-col bg-gradient-to-b from-blue-950 via-indigo-950 to-slate-950 text-blue-100 transition-transform lg:relative lg:translate-x-0 ${sidebarOpen ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex h-16 items-center justify-between border-b border-white/10 px-5">
          <Link to="/student" className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-sky-400 to-teal-400 text-slate-950 shadow-sm">
              <BookOpenCheck className="h-4.5 w-4.5" />
            </div>
            <div className="min-w-0">
              <span className="block text-xs font-bold leading-tight text-white">Handwritten Notebook Analysis</span>
              <span className="block text-[9px] font-semibold uppercase tracking-wider text-amber-300">Automated Feedback · Student</span>
            </div>
          </Link>
          <button type="button" className="rounded-lg p-1 text-blue-200 hover:text-white lg:hidden" onClick={() => setSidebarOpen(false)} aria-label="Close sidebar">
            <X className="h-5 w-5" />
          </button>
        </div>
        <nav className="mt-5 flex-1 space-y-1.5 px-3">
          {NAV_ITEMS.map(({ label, path, icon: Icon, exact }) => (
            <NavLink
              key={path}
              to={path}
              end={exact}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                `group flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition-all ${
                  isActive
                    ? 'bg-gradient-to-r from-sky-500/30 to-teal-500/20 text-white border-l-4 border-l-amber-400 shadow-xs'
                    : 'text-blue-200/80 hover:bg-white/10 hover:text-white'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <Icon className={`h-4 w-4 flex-shrink-0 ${isActive ? 'text-amber-300' : 'text-sky-300/70 group-hover:text-sky-200'}`} />
                  <span className="truncate">{label}</span>
                </>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-white/10 p-4">
          <div className="rounded-xl bg-white/10 border border-white/15 px-3 py-2.5 flex items-center gap-2.5">
            <GraduationCap className="h-4 w-4 text-amber-300 flex-shrink-0" />
            <div className="min-w-0">
              <p className="text-xs font-semibold text-white truncate">Student Workspace</p>
              <p className="text-[11px] text-blue-200/80 truncate">Syllabus-grounded grading</p>
            </div>
          </div>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-16 items-center justify-between border-b border-slate-200/80 bg-white/90 backdrop-blur-md px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <button type="button" className="rounded-xl p-2 text-slate-500 hover:bg-slate-100 lg:hidden" onClick={() => setSidebarOpen(true)} aria-label="Open sidebar">
              <Menu className="h-5 w-5" />
            </button>
            <span className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-sky-200 bg-sky-50 px-3 py-1 text-xs font-semibold text-sky-700">
              <GraduationCap className="h-3.5 w-3.5" /> Student Workspace
            </span>
          </div>
          <AvatarMenu />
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

export default StudentLayout;
