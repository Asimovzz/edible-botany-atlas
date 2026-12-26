export interface CourseSource { title: string; pages: string; file?: string }
export interface Plant {
  id: string;
  name: string;
  latin: string;
  family: string;
  aliases: string[];
  organ: string;
  part: string;
  discovery: string;
  story: string;
  tip: string;
  related: string[];
  source: CourseSource;
  additionalSources?: CourseSource[];
  topics: string[];
  keywords?: string[];
  image: string;
}
export interface Observation {
  id: string;
  name: string;
  slug: string | null;
  note: string;
  shared: boolean;
  photo_url: string;
  created_at: string;
}
export interface Personal {
  favorites: string[];
  observations: Observation[];
  manual_only?: boolean;
}
export interface Identification {
  photo_id: string;
  status: 'matched' | 'candidates' | 'unavailable' | 'unknown' | 'error' | 'manual';
  evidence?: string;
  model?: string;
  candidates: { name: string; slug?: string | null; related?: string[] }[];
  message: string;
}
export async function api<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try { response = await fetch(url, { credentials: 'same-origin', ...init }); }
  catch { throw new Error('网络连接失败，请检查网络后重试。'); }
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    const fallback = response.status === 404 ? '这条记录不存在，或已经撤回分享。' : '请求未完成，请稍后重试。';
    throw new Error(typeof detail.detail === 'string' ? detail.detail : fallback);
  }
  return response.status === 204 ? undefined as T : response.json();
}
export function jsonRequest(method: string, body: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}
export const messageOf = (error: unknown) => error instanceof Error ? error.message : '操作失败，请重试。';
export const dateText = (date: string) => new Date(date).toLocaleDateString('zh-CN');
export function matchesPlant(plant: Plant, query: string) {
  const key = query.trim().normalize('NFKC').toLowerCase();
  if (!key) return true;
  return [plant.name, ...plant.aliases, ...(plant.keywords ?? []), plant.family, plant.organ,
    plant.part, plant.latin, plant.source.title, ...(plant.topics ?? [])]
    .some(value => value.normalize('NFKC').toLowerCase().includes(key));
}
export const go = (path: string) => { window.location.hash = path; };
