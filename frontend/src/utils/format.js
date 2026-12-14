export function errorMessage(error) {
  const detail = error?.response?.data?.detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join('; ');
  return detail || error?.message || 'The request could not be completed.';
}

export function statusVariant(status) {
  if (status === 'COMPLETED') return 'success';
  if (status === 'FAILED') return 'danger';
  return 'warning';
}

export function statusLabel(status) {
  return { COMPLETED: 'Graded', PROCESSING: 'Processing', REVIEW_REQUIRED: 'Needs review', FAILED: 'Failed' }[status] || status;
}

export function graderLabel(grader) {
  if (!grader) return 'Unknown';
  if (grader === 'heuristic' || grader === 'rule_based') return 'Rule-based grader (offline)';
  if (grader.startsWith('heuristic')) return 'Rule-based grader (LLM fallback)';
  if (grader === 'none') return 'No grading needed';
  const tuned = grader.includes('+adapter') ? ' (fine-tuned)' : '';
  if (grader.startsWith('microsoft')) return `Microsoft Phi${tuned}`;
  if (grader.startsWith('meta')) return `Meta Llama${tuned}`;
  if (grader.startsWith('llm')) return 'LLM grader';
  return grader;
}

export function subjectLabel(subject) {
  return { english: 'English', maths: 'Maths', evs: 'EVS' }[subject] || subject;
}

export function percent(value) {
  return value == null ? 'n/a' : `${Math.round(value * 100)}%`;
}

export async function downloadBlob(axiosInstance, url, filename) {
  const { data } = await axiosInstance.get(url, { responseType: 'blob' });
  const objectUrl = URL.createObjectURL(data);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export async function openBlob(axiosInstance, url) {
  // Open the tab synchronously (inside the click) so popup blockers allow it, then point it at the PDF.
  const tab = window.open('', '_blank');
  if (tab) {
    tab.opener = null;
    tab.document.title = 'Loading PDF…';
  }
  try {
    const { data } = await axiosInstance.get(url, { responseType: 'blob' });
    const objectUrl = URL.createObjectURL(new Blob([data], { type: 'application/pdf' }));
    if (tab) tab.location.href = objectUrl;
    else window.location.href = objectUrl;
    setTimeout(() => URL.revokeObjectURL(objectUrl), 120000);
  } catch (error) {
    if (tab) tab.close();
    throw error;
  }
}

export const MARK_OPTIONS = [1, 2, 3, 4, 5, 8, 10];
