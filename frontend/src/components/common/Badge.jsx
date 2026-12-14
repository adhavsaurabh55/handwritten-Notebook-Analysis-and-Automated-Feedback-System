const variantMap = {
  primary: 'bg-blue-50 text-blue-700 border-blue-200/80',
  secondary: 'bg-teal-50 text-teal-700 border-teal-200/80',
  success: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  warning: 'bg-amber-50 text-amber-800 border-amber-200/80',
  danger: 'bg-rose-50 text-rose-700 border-rose-200/80',
  info: 'bg-sky-50 text-sky-700 border-sky-200/80',
  gray: 'bg-slate-100 text-slate-700 border-slate-200',
};

const sizeMap = {
  xs: 'px-1.5 py-0.5 text-[10px]',
  sm: 'px-2.5 py-0.5 text-xs',
  md: 'px-3 py-1 text-xs',
  lg: 'px-3.5 py-1 text-sm',
};

function Badge({
  variant = 'primary',
  size = 'sm',
  dot = false,
  removable = false,
  onRemove,
  className = '',
  children,
}) {
  return (
    <span
      className={`
        inline-flex items-center gap-1.5 font-semibold rounded-full border
        ${variantMap[variant]} ${sizeMap[size]}
        ${className}
      `}
    >
      {dot && <span className={`h-1.5 w-1.5 rounded-full ${variant === 'primary' ? 'bg-blue-600' : variant === 'secondary' ? 'bg-teal-600' : 'bg-current'}`} />}
      {children}
      {removable && (
        <button onClick={onRemove} className="ml-0.5 hover:opacity-70 transition-opacity" aria-label="Remove">
          <svg className="h-3 w-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>
      )}
    </span>
  );
}

export default Badge;

