import { Inbox } from 'lucide-react';

const sizeMap = { sm: 'py-8', md: 'py-12', lg: 'py-20' };
const iconSizeMap = { sm: 'h-10 w-10', md: 'h-16 w-16', lg: 'h-24 w-24' };
const titleSizeMap = { sm: 'text-base', md: 'text-lg', lg: 'text-xl' };

function EmptyState({
  icon,
  title = 'No data found',
  description,
  action,
  size = 'md',
  className = '',
}) {
  return (
    <div className={`flex flex-col items-center justify-center text-center px-4 ${sizeMap[size]} ${className}`}>
      <div className={`text-gray-200 mb-4 ${iconSizeMap[size]}`}>
        {icon || <Inbox className="w-full h-full" />}
      </div>
      <h3 className={`${titleSizeMap[size]} font-semibold text-gray-900`}>{title}</h3>
      {description && <p className="mt-1 text-sm text-gray-500 max-w-sm">{description}</p>}
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}

export default EmptyState;

