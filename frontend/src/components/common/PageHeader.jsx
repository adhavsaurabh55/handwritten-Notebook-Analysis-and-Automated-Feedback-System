import Breadcrumb from './Breadcrumb';

function PageHeader({
  title,
  description,
  breadcrumbs,
  actions,
  className = '',
}) {
  return (
    <div className={`mb-6 sm:mb-8 pb-5 border-b border-slate-200/80 ${className}`}>
      {breadcrumbs && <Breadcrumb items={breadcrumbs} className="mb-3" />}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
        <div>
          <div className="h-1 w-12 rounded-full bg-gradient-to-r from-blue-600 via-indigo-600 to-teal-500 mb-2.5" />
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">{title}</h1>
          {description && <p className="mt-1.5 text-sm text-slate-600 max-w-2xl">{description}</p>}
        </div>
        {actions && <div className="flex items-center gap-3 flex-shrink-0">{actions}</div>}
      </div>
    </div>
  );
}

export default PageHeader;

