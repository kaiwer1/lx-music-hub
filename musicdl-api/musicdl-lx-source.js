/*!
 * @name MusicDL 自建聚合音源
 * @description 基于 CharlesPikachu/musicdl 自建聚合音源，支持五大平台与跨平台灰歌换源
 * @version 1.1.0
 * @author SelfHosted
 * @homepage http://192.168.1.100:9528/musicdl
 */

const CONFIG = {
  // 改成你的网关地址（含 /musicdl 路径前缀；若直接连接容器则去掉 /musicdl）
  API_BASE_URL: 'http://192.168.1.100:9528/musicdl',
  // 必须与服务端 .env / docker-compose.yml 中的 API_KEY 一致
  API_KEY: 'change-me-to-a-strong-random-key',
  // 单次请求超时时间（毫秒）
  TIMEOUT: 30000,
}

const { EVENT_NAMES, request, on, send } = globalThis.lx

const SUPPORTED_SOURCES = {
  kw: {
    name: '酷我音乐',
    type: 'music',
    actions: ['musicUrl'],
    qualitys: ['128k', '320k', 'flac', 'flac24bit'],
  },
  kg: {
    name: '酷狗音乐',
    type: 'music',
    actions: ['musicUrl'],
    qualitys: ['128k', '320k', 'flac', 'flac24bit'],
  },
  tx: {
    name: 'QQ音乐',
    type: 'music',
    actions: ['musicUrl'],
    qualitys: ['128k', '320k', 'flac', 'flac24bit'],
  },
  wy: {
    name: '网易云音乐',
    type: 'music',
    actions: ['musicUrl'],
    qualitys: ['128k', '320k', 'flac', 'flac24bit'],
  },
  mg: {
    name: '咪咕音乐',
    type: 'music',
    actions: ['musicUrl'],
    qualitys: ['128k', '320k', 'flac', 'flac24bit'],
  },
}

function buildQuery(params) {
  const parts = []
  for (const key of Object.keys(params)) {
    const val = params[key]
    if (val !== undefined && val !== null && String(val).trim() !== '') {
      parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(val).trim())}`)
    }
  }
  return parts.join('&')
}

function httpRequest(url, options) {
  return new Promise((resolve, reject) => {
    request(url, options, (err, resp) => {
      if (err) return reject(err instanceof Error ? err : new Error(String(err)))
      if (!resp) return reject(new Error('空响应'))

      let body = resp.body
      if (typeof body === 'string') {
        try {
          body = JSON.parse(body)
        } catch (_) {
          // keep raw string if not JSON
        }
      }

      const statusCode = resp.statusCode || 200
      if (statusCode >= 400) {
        const detail = body && typeof body === 'object' ? (body.detail || body.message || JSON.stringify(body)) : String(body || statusCode)
        return reject(new Error(`HTTP ${statusCode}: ${detail}`))
      }

      resolve(body)
    })
  })
}

function extractSongId(source, musicInfo) {
  if (!musicInfo || typeof musicInfo !== 'object') return ''
  if (source === 'kg') {
    return musicInfo.hash || musicInfo.songmid || musicInfo.id || ''
  }
  if (source === 'mg') {
    return musicInfo.copyrightId || musicInfo.songmid || musicInfo.id || ''
  }
  return musicInfo.songmid || musicInfo.id || ''
}

async function fetchMusicUrl(source, info) {
  const musicInfo = (info && info.musicInfo) || {}
  const quality = (info && info.type) || '320k'
  const baseUrl = String(CONFIG.API_BASE_URL || '').replace(/\/+$/, '')

  if (!baseUrl) {
    throw new Error('请先在音源脚本中配置 API_BASE_URL')
  }

  const query = buildQuery({
    source,
    id: extractSongId(source, musicInfo),
    name: musicInfo.name || '',
    singer: musicInfo.singer || musicInfo.artist || '',
    album: musicInfo.albumName || musicInfo.album || '',
    interval: musicInfo.interval || '',
    quality,
  })

  const headers = {
    Accept: 'application/json',
  }
  if (CONFIG.API_KEY) {
    headers['X-API-Key'] = CONFIG.API_KEY
  }

  const data = await httpRequest(`${baseUrl}/api/v1/url?${query}`, {
    method: 'GET',
    timeout: CONFIG.TIMEOUT,
    headers,
  })

  if (!data || typeof data !== 'object' || !data.url) {
    const reason = data && data.detail ? data.detail : '未获取到可播放的音频链接'
    throw new Error(reason)
  }

  return data.url
}

on(EVENT_NAMES.request, async ({ source, action, info }) => {
  if (!SUPPORTED_SOURCES[source]) {
    throw new Error(`不支持的音乐平台: ${source}`)
  }
  if (action !== 'musicUrl') {
    throw new Error(`不支持的操作: ${action}`)
  }
  return fetchMusicUrl(source, info)
})

send(EVENT_NAMES.inited, {
  status: true,
  openDevTools: false,
  sources: SUPPORTED_SOURCES,
})
