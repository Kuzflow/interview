import { createServer, request } from 'node:http'
import { readFile } from 'node:fs/promises'
import { extname } from 'node:path'

const contentTypes = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
}

function proxy(req, res) {
  const headers = {}
  for (const key of ['accept', 'content-type', 'content-length']) {
    if (req.headers[key]) headers[key] = req.headers[key]
  }
  const upstream = request({
    host: '127.0.0.1', port: 8817,
    path: req.url, method: req.method, headers,
    timeout: 0,
  }, (reply) => {
    res.writeHead(reply.statusCode, {
      'content-type': reply.headers['content-type'] || 'application/json',
      'cache-control': 'no-store',
    })
    reply.on('error', () => res.destroy())
    reply.pipe(res)
  })
  upstream.on('error', () => {
    if (res.headersSent) return res.destroy()
    res.writeHead(502, { 'content-type': 'application/json; charset=utf-8' })
    res.end(JSON.stringify({ detail: '服务连接中断，请重试' }))
  })
  req.on('aborted', () => upstream.destroy())
  req.pipe(upstream)
}

const server = createServer({ requestTimeout: 0 }, async (req, res) => {
  const url = req.url.split('?')[0]
  res.setHeader('X-Content-Type-Options', 'nosniff')
  res.setHeader('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
  if (url.startsWith('/api/')) {
    if (req.headers['sec-fetch-site'] === 'cross-site') return res.writeHead(403).end()
    return proxy(req, res)
  }
  const page = ['/', '/ask', '/ask/'].includes(url)
  if (!page && url !== '/folio.svg' && !/^\/assets\/[\w.-]+\.(css|js|svg)$/.test(url)) {
    return res.writeHead(404).end()
  }
  const file = page ? '/index.html' : url
  try {
    const data = await readFile(new URL('./dist' + file, import.meta.url))
    res.writeHead(200, {
      'content-type': contentTypes[extname(file)],
      'cache-control': url.startsWith('/assets/') ? 'public, max-age=31536000, immutable' : 'no-cache',
    })
    res.end(data)
  } catch {
    res.writeHead(404).end()
  }
})
server.listen(4317, '127.0.0.1', () => console.log('拾页 http://127.0.0.1:4317'))
