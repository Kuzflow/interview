import { useEffect, useRef, useState } from 'react'

const busy = (item) => item.status === 'queued' || item.status === 'running'
const fileLimit = 30 * 1024 * 1024

async function request(path, init = {}) {
  let response
  try {
    response = await fetch('/api/' + path, { cache: 'no-store', ...init })
  } catch {
    throw new Error('网络连接中断，请重试')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : '请求失败，请重试')
  }
  return data
}

function useFeed(path) {
  const [records, setRecords] = useState([])
  const [connected, setConnected] = useState(null)
  const current = useRef(0)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let timer
    let fetching = false
    async function refresh() {
      if (fetching || signal.aborted) return
      clearTimeout(timer)
      fetching = true
      let delay = 3000
      try {
        const entries = await request(path, { signal })
        if (signal.aborted || current.current !== revision) return
        setRecords(entries)
        setConnected(true)
        delay = entries.some(busy) ? 1600 : 15000
      } catch {
        if (!signal.aborted && current.current === revision) setConnected(false)
      } finally {
        fetching = false
        if (!signal.aborted) timer = setTimeout(refresh, delay)
      }
    }
    refresh()
    window.addEventListener('focus', refresh)
    window.addEventListener('online', refresh)
    return () => {
      controller.abort()
      clearTimeout(timer)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('online', refresh)
    }
  }, [path, revision])

  function add(entry) {
    current.current += 1
    setRevision(current.current)
    setRecords((list) => [entry, ...list.filter((record) => record.id !== entry.id)])
    setConnected(true)
  }
  return { records, connected, add }
}

export function useLibrary() {
  const docs = useFeed('documents')
  const history = useFeed('questions')
  const [incoming, setIncoming] = useState([])
  const [uploadErrors, setUploadErrors] = useState([])
  const [posting, setPosting] = useState(false)
  const [draft, setDraft] = useState('')
  const [questionError, setQuestionError] = useState('')
  const submitting = useRef(false)

  async function upload(files) {
    if (!files.length) return
    const accepted = []
    const errors = []
    for (const file of files) {
      let error
      if (!/\.(pdf|docx)$/i.test(file.name)) error = '仅支持 DOCX、PDF'
      else if (!file.size) error = '文件为空'
      else if (file.size > fileLimit) error = '文件超过 30 MB'
      if (error) errors.push(file.name + ' · ' + error)
      else accepted.push({ file, key: crypto.randomUUID() })
    }
    setUploadErrors(errors)
    setIncoming((current) => [...current, ...accepted])
    for (const { file, key } of accepted) {
      const body = new FormData()
      body.append('file', file)
      try {
        const entry = await request('documents', { method: 'POST', body })
        docs.add(entry)
      } catch (error) {
        setUploadErrors((list) => [...list, file.name + ' · ' + error.message])
      } finally {
        setIncoming((list) => list.filter((item) => item.key !== key))
      }
    }
  }

  async function ask(question) {
    if (submitting.current) return false
    submitting.current = true
    setQuestionError('')
    setPosting(true)
    try {
      const entry = await request('questions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
      })
      history.add(entry)
      setDraft('')
      return true
    } catch (error) {
      setQuestionError(error.message)
      return false
    } finally {
      submitting.current = false
      setPosting(false)
    }
  }

  return {
    documents: docs.records, questions: history.records,
    connected: docs.connected, chatConnected: docs.connected && history.connected,
    incoming, upload, ask, posting, draft, setDraft,
    ready: docs.records.filter((doc) => doc.status === 'ready').length,
    processing: docs.records.some(busy) || incoming.length > 0,
    uploadErrors, questionError,
    clearUploads: () => setUploadErrors([]),
    clearQuestion: () => setQuestionError(''),
  }
}
