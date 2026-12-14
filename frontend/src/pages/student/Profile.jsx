import { useContext } from 'react';
import { useNavigate } from 'react-router-dom';
import { LogOut, Mail, ShieldCheck, User } from 'lucide-react';

import { Button, Card, PageHeader } from '../../components/common';
import { AuthContext } from '../../context/auth-context';

function StudentProfile() {
  const { user, logout } = useContext(AuthContext);
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="space-y-6 pb-8">
      <PageHeader title="My Profile" description="Account details from your authenticated session." />
      <Card>
        <div className="flex items-center gap-4">
          <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-700 to-teal-600 text-white shadow-sm">
            <User className="h-7 w-7" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-slate-900">{user?.name || 'Student'}</h2>
            <p className="text-sm capitalize text-slate-500">{user?.role || 'student'} account</p>
          </div>
        </div>
        <dl className="mt-6 grid gap-4 border-t border-slate-100 pt-5 sm:grid-cols-2">
          <div className="rounded-xl bg-slate-50 p-3.5 border border-slate-100">
            <dt className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500"><Mail className="h-4 w-4 text-blue-700" />Email</dt>
            <dd className="mt-1 text-sm font-medium text-slate-900">{user?.email || 'Not available'}</dd>
          </div>
          <div className="rounded-xl bg-slate-50 p-3.5 border border-slate-100">
            <dt className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500"><ShieldCheck className="h-4 w-4 text-teal-600" />Role</dt>
            <dd className="mt-1 text-sm font-medium capitalize text-slate-900">{user?.role || 'student'}</dd>
          </div>
        </dl>
      </Card>
      <Card>
        <p className="text-sm text-slate-600">Scores and evaluation feedback are available in your submission history.</p>
        <Button className="mt-4" variant="danger" onClick={handleLogout}><LogOut className="h-4 w-4" />Sign out</Button>
      </Card>
    </div>
  );
}

export default StudentProfile;
