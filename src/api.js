const BASE = import.meta.env.VITE_API_URL || '/api';
export async function api(path, options = {}) {
  let response;
  try { response = await fetch(`${BASE}${path}`, options); }
  catch { throw new Error('Não foi possível conectar à API. Verifique se o backend está iniciado.'); }
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(typeof payload.detail === 'string' ? payload.detail : `Erro na API (${response.status}).`);
  }
  if (response.status === 204) return;
  return response.json();
}
