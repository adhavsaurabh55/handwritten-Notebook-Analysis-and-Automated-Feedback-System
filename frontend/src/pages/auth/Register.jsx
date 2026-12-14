import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useForm, useWatch } from 'react-hook-form';
import { User, Mail, Lock, Eye, EyeOff, Loader2, BookOpenCheck, GraduationCap, ClipboardCheck, AlertCircle, Check } from 'lucide-react';
import { useAuth } from '../../hooks/useAuth';

const roles = [
  {
    value: 'student',
    icon: GraduationCap,
    title: 'Student',
    description: 'Upload notebooks, view marks, feedback and progress.',
  },
  {
    value: 'teacher',
    icon: ClipboardCheck,
    title: 'Teacher',
    description: 'Review student notebooks, analytics and similarity reports.',
  },
];

function Register() {
  const { register: registerUser } = useAuth();
  const navigate = useNavigate();
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [serverError, setServerError] = useState('');
  const [loading, setLoading] = useState(false);

  const {
    register,
    handleSubmit,
    control,
    getValues,
    formState: { errors },
  } = useForm({
    defaultValues: {
      name: '',
      email: '',
      password: '',
      confirmPassword: '',
      role: 'student',
      inviteCode: '',
    },
  });

  const selectedRole = useWatch({ control, name: 'role' });

  const onSubmit = async (data) => {
    setServerError('');
    setLoading(true);

    try {
      const user = await registerUser({
        name: data.name,
        email: data.email,
        password: data.password,
        role: data.role,
        invite_code: data.role === 'teacher' ? data.inviteCode : undefined,
      });

      if (user.role === 'student') {
        navigate('/student', { replace: true });
      } else {
        navigate('/teacher', { replace: true });
      }
    } catch (err) {
      setServerError(err.message || 'Registration failed. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-[calc(100vh-4rem)] bg-gradient-to-br from-blue-50 via-indigo-50/70 to-teal-50 flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-lg">
        {/* Header */}
        <div className="text-center mb-7">
          <div className="inline-flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-700 via-indigo-700 to-teal-600 shadow-lg shadow-blue-900/20 mb-4">
            <BookOpenCheck className="h-7 w-7 text-white" />
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900">Create Your Account</h1>
          <p className="mt-1.5 text-slate-600 text-sm">
            Register as a Student or Teacher to access syllabus-grounded evaluation.
          </p>
        </div>

        {/* Card */}
        <div className="bg-white rounded-3xl shadow-xl shadow-blue-950/[0.08] border border-slate-200/80 border-t-4 border-t-indigo-600 p-7 sm:p-8">
          {/* Server error */}
          {serverError && (
            <div className="bg-rose-50 border border-rose-200 text-rose-700 text-sm rounded-xl px-4 py-3 mb-6 flex items-start gap-2.5">
              <AlertCircle className="h-4 w-4 flex-shrink-0 mt-0.5" />
              <span>{serverError}</span>
            </div>
          )}

          <form onSubmit={handleSubmit(onSubmit)} className="space-y-5">
            {/* Full Name */}
            <div>
              <label htmlFor="name" className="block text-sm font-medium text-slate-700 mb-1.5">
                Full Name
              </label>
              <div className="relative">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                  <User className="h-4 w-4 text-slate-400" />
                </div>
                <input
                  id="name"
                  type="text"
                  placeholder="John Doe"
                  {...register('name', {
                    required: 'Full name is required',
                    minLength: { value: 2, message: 'Name must be at least 2 characters' },
                  })}
                  className={`w-full pl-10 pr-4 py-2.5 border text-sm rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-600/20 transition-all ${
                    errors.name
                      ? 'border-rose-300 focus:border-rose-400 bg-rose-50/30'
                      : 'border-slate-200 focus:border-blue-600 bg-white'
                  }`}
                />
              </div>
              {errors.name && (
                <p className="mt-1.5 text-xs text-rose-600 flex items-center gap-1">
                  <AlertCircle className="h-3.5 w-3.5" />
                  {errors.name.message}
                </p>
              )}
            </div>

            {/* Email */}
            <div>
              <label htmlFor="reg-email" className="block text-sm font-medium text-slate-700 mb-1.5">
                Email Address
              </label>
              <div className="relative">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                  <Mail className="h-4 w-4 text-slate-400" />
                </div>
                <input
                  id="reg-email"
                  type="email"
                  placeholder="you@example.com"
                  {...register('email', {
                    required: 'Email is required',
                    pattern: {
                      value: /^[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}$/i,
                      message: 'Please enter a valid email address',
                    },
                  })}
                  className={`w-full pl-10 pr-4 py-2.5 border text-sm rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-600/20 transition-all ${
                    errors.email
                      ? 'border-rose-300 focus:border-rose-400 bg-rose-50/30'
                      : 'border-slate-200 focus:border-blue-600 bg-white'
                  }`}
                />
              </div>
              {errors.email && (
                <p className="mt-1.5 text-xs text-rose-600 flex items-center gap-1">
                  <AlertCircle className="h-3.5 w-3.5" />
                  {errors.email.message}
                </p>
              )}
            </div>

            {/* Password */}
            <div className="grid sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="reg-password" className="block text-sm font-medium text-slate-700 mb-1.5">
                  Password
                </label>
                <div className="relative">
                  <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                    <Lock className="h-4 w-4 text-slate-400" />
                  </div>
                  <input
                    id="reg-password"
                    type={showPassword ? 'text' : 'password'}
                    placeholder="At least 8 chars"
                    {...register('password', {
                      required: 'Password is required',
                      minLength: { value: 8, message: 'Password must be at least 8 characters' },
                    })}
                    className={`w-full pl-10 pr-10 py-2.5 border text-sm rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-600/20 transition-all ${
                      errors.password
                        ? 'border-rose-300 focus:border-rose-400 bg-rose-50/30'
                        : 'border-slate-200 focus:border-blue-600 bg-white'
                    }`}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 transition-colors"
                    tabIndex={-1}
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                {errors.password && (
                  <p className="mt-1.5 text-xs text-rose-600 flex items-center gap-1">
                    <AlertCircle className="h-3.5 w-3.5" />
                    {errors.password.message}
                  </p>
                )}
              </div>

              {/* Confirm Password */}
              <div>
                <label htmlFor="confirmPassword" className="block text-sm font-medium text-slate-700 mb-1.5">
                  Confirm Password
                </label>
                <div className="relative">
                  <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                    <Lock className="h-4 w-4 text-slate-400" />
                  </div>
                  <input
                    id="confirmPassword"
                    type={showConfirmPassword ? 'text' : 'password'}
                    placeholder="Repeat password"
                    {...register('confirmPassword', {
                      required: 'Please confirm your password',
                      validate: (value) => value === getValues('password') || 'Passwords do not match',
                    })}
                    className={`w-full pl-10 pr-10 py-2.5 border text-sm rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-600/20 transition-all ${
                      errors.confirmPassword
                        ? 'border-rose-300 focus:border-rose-400 bg-rose-50/30'
                        : 'border-slate-200 focus:border-blue-600 bg-white'
                    }`}
                  />
                  <button
                    type="button"
                    onClick={() => setShowConfirmPassword((prev) => !prev)}
                    className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 transition-colors"
                    tabIndex={-1}
                  >
                    {showConfirmPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                {errors.confirmPassword && (
                  <p className="mt-1.5 text-xs text-rose-600 flex items-center gap-1">
                    <AlertCircle className="h-3.5 w-3.5" />
                    {errors.confirmPassword.message}
                  </p>
                )}
              </div>
            </div>

            {/* Role Selection - Selectable Cards */}
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-2.5">I want to register as</label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {roles.map((role) => {
                  const isSelected = selectedRole === role.value;
                  const RoleIcon = role.icon;
                  return (
                    <label
                      key={role.value}
                      className={`relative flex flex-col p-4 border-2 rounded-2xl cursor-pointer transition-all ${
                        isSelected
                          ? 'border-blue-700 bg-blue-50/60 shadow-sm shadow-blue-900/5'
                          : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/60'
                      }`}
                    >
                      <input
                        type="radio"
                        value={role.value}
                        className="sr-only"
                        {...register('role', { required: 'Please select a role' })}
                      />
                      <div className="flex items-start gap-3">
                        <div className={`h-9 w-9 rounded-xl flex items-center justify-center flex-shrink-0 ${isSelected ? 'bg-blue-700 text-white' : 'bg-slate-100 text-slate-600'}`}>
                          <RoleIcon className="h-4.5 w-4.5" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className={`text-sm font-bold ${isSelected ? 'text-blue-800' : 'text-slate-900'}`}>
                            {role.title}
                          </p>
                          <p className="text-xs text-slate-500 mt-0.5 leading-relaxed">
                            {role.description}
                          </p>
                        </div>
                        {isSelected && (
                          <div className="flex-shrink-0 h-5 w-5 rounded-full bg-blue-700 flex items-center justify-center">
                            <Check className="h-3 w-3 text-white stroke-[3]" />
                          </div>
                        )}
                      </div>
                    </label>
                  );
                })}
              </div>
              {errors.role && (
                <p className="mt-1.5 text-xs text-rose-600 flex items-center gap-1">
                  <AlertCircle className="h-3.5 w-3.5" />
                  {errors.role.message}
                </p>
              )}
            </div>

            {selectedRole === 'teacher' && (
              <div className="rounded-2xl border border-teal-200 bg-teal-50/50 p-4">
                <label htmlFor="inviteCode" className="block text-sm font-semibold text-teal-900 mb-1.5">
                  Teacher invite code
                </label>
                <input
                  id="inviteCode"
                  type="text"
                  placeholder="Ask your administrator (demo: teacher-demo-2026)"
                  className="w-full rounded-xl border border-teal-200 bg-white px-3.5 py-2.5 text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20"
                  {...register('inviteCode', { required: 'An invite code is required for teacher accounts' })}
                />
                {errors.inviteCode && <p className="mt-1.5 text-xs text-rose-600">{errors.inviteCode.message}</p>}
              </div>
            )}

            {/* Submit */}
            <button
              type="submit"
              disabled={loading}
              className="w-full bg-blue-700 text-white py-2.5 rounded-xl font-semibold text-sm hover:bg-blue-800 disabled:opacity-50 disabled:cursor-not-allowed transition-all flex items-center justify-center gap-2 shadow-sm shadow-blue-900/20"
            >
              {loading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Creating account...
                </>
              ) : (
                'Create Account'
              )}
            </button>
          </form>
        </div>

        {/* Footer link */}
        <p className="text-sm text-slate-600 text-center mt-6">
          Already have an account?{' '}
          <Link to="/login" className="text-blue-700 hover:text-blue-800 font-semibold transition-colors">
            Sign In
          </Link>
        </p>
      </div>
    </div>
  );
}

export default Register;

