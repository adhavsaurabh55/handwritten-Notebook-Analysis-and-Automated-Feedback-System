import { useEffect, useState } from 'react';
import { ImageOff } from 'lucide-react';

import axiosInstance from '../../services/axios';

function SubmissionPageImage({ url, alt = 'Original student answer sheet', className = '' }) {
  const [pageSelection, setPageSelection] = useState({ url, page: 1 });
  const [image, setImage] = useState({ key: '', src: '', failed: false });
  const [pageCountState, setPageCountState] = useState({ url: '', count: 1 });
  const page = pageSelection.url === url ? pageSelection.page : 1;
  const requestKey = `${url}:${page}`;
  const src = image.key === requestKey ? image.src : '';
  const failed = image.key === requestKey && image.failed;
  const pageCount = pageCountState.url === url ? pageCountState.count : 1;

  useEffect(() => {
    let active = true;
    let objectUrl = '';
    const requestUrl = url.includes('page=')
      ? url.replace(/([?&]page=)\d+/, `$1${page}`)
      : `${url}${url.includes('?') ? '&' : '?'}page=${page}`;
    axiosInstance
      .get(requestUrl, { responseType: 'blob' })
      .then(({ data, headers }) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(new Blob([data], { type: data.type || headers['content-type'] || 'image/png' }));
        setImage({ key: requestKey, src: objectUrl, failed: false });
        setPageCountState({ url, count: Number(headers['x-page-count']) || 1 });
      })
      .catch(() => {
        if (active) setImage({ key: requestKey, src: '', failed: true });
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [requestKey, url, page]);

  const changePage = (nextPage) => setPageSelection({ url, page: nextPage });

  if (failed) {
    return (
      <div className={`flex items-center gap-2 rounded-lg border border-dashed border-gray-200 bg-white p-3 text-xs text-gray-500 ${className}`}>
        <ImageOff className="h-4 w-4" />Original answer image unavailable.
      </div>
    );
  }
  if (!src) {
    return <div className={`h-40 animate-pulse rounded-lg bg-gray-100 ${className}`} />;
  }
  return (
    <div className={className}>
      <img
        src={src}
        alt={`${alt}, page ${page}`}
        className="max-h-72 w-full rounded-lg border border-gray-200 bg-white object-contain"
      />
      {pageCount > 1 && (
        <div className="mt-2 flex items-center justify-between text-xs text-gray-600">
          <button type="button" disabled={page <= 1} onClick={() => changePage(page - 1)} className="rounded px-2 py-1 disabled:opacity-40">
            Previous page
          </button>
          <span>Page {page} of {pageCount}</span>
          <button type="button" disabled={page >= pageCount} onClick={() => changePage(page + 1)} className="rounded px-2 py-1 disabled:opacity-40">
            Next page
          </button>
        </div>
      )}
    </div>
  );
}

export default SubmissionPageImage;
