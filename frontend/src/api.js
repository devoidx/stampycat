async function req(path, opts = {}) {
  const r = await fetch(path, opts)
  if (!r.ok) {
    let msg = `${r.status}`
    try {
      const j = await r.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* not JSON */ }
    throw new Error(msg)
  }
  return r.status === 204 ? null : r.json()
}

const json = (method, body) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  meta: () => req('/api/meta'),
  stats: () => req('/api/stats'),
  albums: () => req('/api/albums'),
  createAlbum: (name, description = '') => req('/api/albums', json('POST', { name, description })),
  deleteAlbum: (id) => req(`/api/albums/${id}`, { method: 'DELETE' }),
  items: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null))
    return req(`/api/items?${qs}`)
  },
  item: (id) => req(`/api/items/${id}`),
  upload: ({ front, back, kind, albumId }) => {
    const fd = new FormData()
    fd.append('front', front)
    if (back) fd.append('back', back)
    fd.append('kind', kind)
    if (albumId) fd.append('album_id', albumId)
    return req('/api/items', { method: 'POST', body: fd })
  },
  patch: (id, body) => req(`/api/items/${id}`, json('PATCH', body)),
  identify: (id) => req(`/api/items/${id}/identify`, { method: 'POST' }),
  identifyWithCorrections: (id, corrections) =>
    req(`/api/items/${id}/identify?use_hints=true`, json('POST', corrections)),
  confirm: (id, body) => req(`/api/items/${id}/confirm`, json('POST', body)),
  remove: (id) => req(`/api/items/${id}`, { method: 'DELETE' }),
  albumPdfUrl: ({ albumId, country, ...o }) => {
    const qs = new URLSearchParams()
    if (albumId) qs.set('album_id', albumId)
    if (country) qs.set('country', country)
    if (o.title?.trim()) qs.set('title', o.title.trim())
    const flags = {
      cover: o.cover, include_unconfirmed: o.includeUnconfirmed, album_look: o.albumLook,
      show_refs: o.showRefs, show_condition: o.showCondition, show_quantity: o.showQuantity,
      include_values: o.includeValues, show_notes: o.showNotes,
    }
    for (const [k, v] of Object.entries(flags)) if (v !== undefined) qs.set(k, v ? 'true' : 'false')
    if (o.groupBy) qs.set('group_by', o.groupBy)
    if (o.pageSize) qs.set('page_size', o.pageSize)
    if (o.orientation) qs.set('orientation', o.orientation)
    if (o.perRow) qs.set('per_row', o.perRow)
    return `/api/export/album.pdf?${qs}`
  },
  imageUrl: (imageId, thumb = false, v = '') =>
    `/api/images/${imageId}?${new URLSearchParams({ ...(thumb ? { thumb: 1 } : {}), ...(v ? { v } : {}) })}`,
  catalogueMatches: (id, { country, year, denomination }) => {
    const qs = new URLSearchParams({ country, denomination: denomination || '' })
    if (year) qs.set('year', year)
    return req(`/api/items/${id}/catalogue-matches?${qs}`)
  },
  catalogueApply: (id, entryId) => req(`/api/items/${id}/catalogue/apply`, json('POST', { entry_id: entryId })),
  colnectStatus: () => req('/api/colnect/status'),
  colnectUsage: () => req('/api/colnect/usage'),
  colnectClearStored: () => req('/api/colnect/clear-stored', { method: 'POST' }),
  colnectPurge: (confirm) => req('/api/colnect/purge', json('POST', { confirm })),
  colnectLookup: (id, body) => req(`/api/items/${id}/colnect/lookup`, json('POST', body)),
  colnectApply: (id, colnectId) => req(`/api/items/${id}/colnect/apply`, json('POST', { colnect_id: colnectId })),
  dismissRotation: (id) => req(`/api/items/${id}/dismiss-rotation`, { method: 'POST' }),
  rotate: (imageId, degrees) => req(`/api/images/${imageId}/rotate?degrees=${degrees}`, { method: 'POST' }),
}

export const label = (s) => (s || '').replace(/_/g, ' ')

export const CONDITION_LABELS = {
  unknown: 'Unknown',
  unused: 'Unused (hinge not checked)',
  mnh: 'MNH: mint, never hinged',
  mounted_mint: 'Mounted mint: unused, hinged',
  used: 'Used',
  fine_used: 'Fine used: light, neat postmark',
  cto: 'CTO: cancelled to order',
}
export const conditionLabel = (c) => CONDITION_LABELS[c] || label(c)

export const fmtValue = (lo, hi, cur = 'GBP') => {
  if (lo == null && hi == null) return '—'
  const f = new Intl.NumberFormat('en-GB', { style: 'currency', currency: cur })
  if (lo != null && hi != null && lo !== hi) return `${f.format(lo)}–${f.format(hi)}`
  return f.format(lo ?? hi)
}
