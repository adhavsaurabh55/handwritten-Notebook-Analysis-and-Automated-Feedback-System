const paddingMap = { none: '', sm: 'p-4', md: 'p-6', lg: 'p-8' };
const shadowMap = {
  none: '',
  sm: 'shadow-sm shadow-slate-900/[0.03]',
  md: 'shadow-sm shadow-slate-900/[0.04]',
  lg: 'shadow-md shadow-slate-900/[0.05]',
  xl: 'shadow-xl shadow-slate-900/[0.07]',
};

function Card({
  header,
  footer,
  padding = 'md',
  shadow = 'md',
  hover = false,
  border = true,
  className = '',
  children,
}) {
  return (
    <div
      className={`
        bg-white rounded-2xl
        ${border ? 'border border-slate-200/80' : ''}
        ${shadowMap[shadow]}
        ${hover ? 'transition-all duration-200 hover:shadow-lg hover:shadow-slate-900/[0.06] hover:-translate-y-0.5' : ''}
        ${className}
      `}
    >
      {header && (
        <div className="px-6 py-4 border-b border-slate-100">
          {header}
        </div>
      )}
      <div className={paddingMap[padding] || paddingMap.md}>
        {children}
      </div>
      {footer && (
        <div className="px-6 py-4 border-t border-slate-100 bg-slate-50/50 rounded-b-2xl">
          {footer}
        </div>
      )}
    </div>
  );
}

export default Card;

