import { useEffect, useState } from 'react';

import axiosInstance from '../services/axios';

/** Grader choice: Automatic / Microsoft / Meta / Rule-based. Unavailable models are listed (disabled) with the reason. */
function ModelSelector({ value, onChange, className = '' }) {
  const [models, setModels] = useState([]);

  useEffect(() => {
    let active = true;
    axiosInstance.get('/models').then(({ data }) => { if (active) setModels(data.models); }).catch(() => {});
    return () => { active = false; };
  }, []);

  const selected = models.find((item) => item.id === value);
  return (
    <div className={className}>
      <label className="block text-sm font-medium text-slate-700">
        Grading model
        <select
          aria-label="Grading model"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 shadow-xs transition-colors focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20"
        >
          {(models.length ? models : [{ id: 'auto', label: 'Automatic (best available)', available: true }]).map((item) => (
            <option key={item.id} value={item.id} disabled={!item.available}>
              {item.label}{item.available ? '' : ' — not installed'}
            </option>
          ))}
        </select>
      </label>
      {selected && !selected.available && selected.issues?.length > 0 && (
        <p className="mt-1.5 text-xs text-amber-700">{selected.issues[0]}</p>
      )}
      {value === 'auto' && models.length > 0 && (
        <p className="mt-1.5 text-xs text-slate-500">
          Uses a fine-tuned Microsoft/Meta model when installed, otherwise the offline rule-based grader.
        </p>
      )}
    </div>
  );
}

export default ModelSelector;
