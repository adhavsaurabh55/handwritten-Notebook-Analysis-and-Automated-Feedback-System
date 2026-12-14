import { useState } from 'react';
import { Outlet, Link } from 'react-router-dom';
import { BookOpenCheck, Menu, X } from 'lucide-react';

function PublicLayout() {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <div className="min-h-screen flex flex-col bg-[#F6F7FB] text-slate-900">
      {/* Navbar */}
      <nav className="w-full bg-white/85 backdrop-blur-md border-b border-slate-200/80 sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex items-center justify-between h-16">
          {/* Logo / Brand */}
          <Link to="/" className="flex items-center gap-2.5 flex-shrink-0">
            <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-blue-700 via-indigo-700 to-teal-600 flex items-center justify-center shadow-sm">
              <BookOpenCheck className="h-5 w-5 text-white" />
            </div>
            <div className="flex flex-col leading-tight">
              <span className="text-sm sm:text-base font-bold tracking-tight text-slate-900">
                Handwritten Notebook Analysis
              </span>
              <span className="text-[11px] font-semibold text-blue-700">
                and Automated Feedback System
              </span>
            </div>
          </Link>

          {/* Nav Links */}
          <div className="hidden md:flex items-center gap-2">
            <Link to="/" className="px-3.5 py-2 text-sm font-medium text-slate-600 hover:text-slate-900 rounded-lg hover:bg-slate-100 transition-colors">
              Home
            </Link>
            <a href="/#workflow" className="px-3.5 py-2 text-sm font-medium text-slate-600 hover:text-slate-900 rounded-lg hover:bg-slate-100 transition-colors">
              Workflow
            </a>
            <Link to="/login" className="px-4 py-2 text-sm font-semibold text-slate-700 hover:text-blue-700 rounded-lg hover:bg-blue-50 transition-colors">
              Sign In
            </Link>
            <Link to="/register" className="px-4 py-2 text-sm font-semibold text-white bg-blue-700 hover:bg-blue-800 rounded-lg transition-colors">
              Register
            </Link>
          </div>

          {/* Mobile menu button */}
          <div className="md:hidden">
            <button
              type="button"
              onClick={() => setMobileOpen((prev) => !prev)}
              aria-label="Toggle navigation menu"
              className="p-2 text-slate-600 hover:text-slate-900 focus:outline-none rounded-xl hover:bg-slate-100"
            >
              {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>

        {mobileOpen && (
          <div className="md:hidden border-t border-slate-200/80 bg-white px-4 py-3 space-y-1.5">
            <Link to="/" onClick={() => setMobileOpen(false)} className="block px-3 py-2 text-sm font-medium text-slate-700 rounded-xl hover:bg-slate-100">
              Home
            </Link>
            <Link to="/login" onClick={() => setMobileOpen(false)} className="block px-3 py-2 text-sm font-semibold text-blue-700 rounded-xl hover:bg-blue-50">
              Sign In
            </Link>
            <Link to="/register" onClick={() => setMobileOpen(false)} className="block px-3 py-2 text-sm font-semibold text-white bg-blue-700 rounded-xl text-center">
              Register
            </Link>
          </div>
        )}
      </nav>

      {/* Main Content */}
      <main className="flex-1">
        <Outlet />
      </main>

      {/* Footer */}
      <footer className="w-full bg-white border-t border-slate-200/80">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <div className="h-7 w-7 rounded-md bg-blue-700 flex items-center justify-center">
              <BookOpenCheck className="h-4 w-4 text-white" />
            </div>
            <p className="text-sm text-slate-500">
              &copy; {new Date().getFullYear()} <span className="font-semibold text-slate-700">Handwritten Notebook Analysis and Automated Feedback System</span>
            </p>
          </div>
          <div className="flex items-center gap-6 text-xs font-medium text-slate-500">
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-slate-600">
              Final Year Engineering Project
            </span>
          </div>
        </div>
      </footer>
    </div>
  );
}

export default PublicLayout;

