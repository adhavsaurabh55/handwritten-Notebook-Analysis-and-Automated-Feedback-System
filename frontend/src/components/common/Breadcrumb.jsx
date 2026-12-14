import { Link } from 'react-router-dom';
import { ChevronRight, Home } from 'lucide-react';

function Breadcrumb({ items = [], showHome = true, className = '' }) {
  return (
    <nav aria-label="Breadcrumb" className={`flex items-center gap-1 text-sm ${className}`}>
      {showHome && (
        <>
          <Link to="/" className="text-slate-400 hover:text-blue-700 transition-colors p-0.5">
            <Home className="h-4 w-4" />
          </Link>
          {items.length > 0 && <ChevronRight className="h-4 w-4 text-slate-300" />}
        </>
      )}
      {items.map((item, index) => {
        const isLast = index === items.length - 1;
        return (
          <span key={item.path || item.label} className="flex items-center gap-1">
            {isLast ? (
              <span className="text-slate-900 font-semibold">{item.label}</span>
            ) : item.path ? (
              <Link to={item.path} className="text-slate-500 hover:text-blue-700 transition-colors">
                {item.label}
              </Link>
            ) : (
              <span className="text-slate-500">{item.label}</span>
            )}
            {!isLast && <ChevronRight className="h-4 w-4 text-slate-300" />}
          </span>
        );
      })}
    </nav>
  );
}

export default Breadcrumb;

