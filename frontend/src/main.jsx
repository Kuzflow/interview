import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  AlertCircle, ArrowUpRight, Check, Files, Inbox, LoaderCircle,
  MessageSquareText, Upload,
} from 'lucide-react'
import { FileIcon, FolderArtwork } from './Artwork'
import { useLibrary } from './useLibrary'
import { QuestionPage } from './QuestionPage'
import { Link, Notice } from './Shared'
import './styles.css'

const isChat = () => ['/ask', '/ask/'].includes(window.location.pathname)

function Header({ chat, connected }) {
  const status = connected === null ? '连接中' : connected ? '已连接' : '连接中断'
  return (
    <header className="header">
      <div className="frame topbar">
        <div className="brand-space" />
        <nav aria-label="主导航">
          <Link href="/" aria-current={!chat ? 'page' : undefined}><Files />文档库</Link>
          <Link href="/ask" aria-current={chat ? 'page' : undefined}><MessageSquareText />AI 问答</Link>
        </nav>
        <span role="status" className="connection" data-state={String(connected)} aria-label={status}>
          <i/><span>{status}</span>
        </span>
      </div>
    </header>
  )
}

function DropZone({ upload }) {
  const picker = useRef(null)
  const [over, setOver] = useState(false)
  useEffect(() => {
    const prevent = (event) => {
      if (event.dataTransfer.types.includes('Files')) event.preventDefault()
    }
    window.addEventListener('dragover', prevent)
    window.addEventListener('drop', prevent)
    return () => {
      window.removeEventListener('dragover', prevent)
      window.removeEventListener('drop', prevent)
    }
  }, [])
  return (
    <>
      <input ref={picker} hidden type="file" accept=".docx,.pdf" multiple
        onChange={(event) => {
          upload(Array.from(event.target.files))
          event.target.value = ''
        }}
      />
      <button type="button" className={'drop-zone' + (over ? ' over' : '')}
        aria-label="选择文件" onClick={() => picker.current.click()}
        onDragOver={(event) => {
          event.preventDefault()
          if (event.dataTransfer.types.includes('Files')) setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault()
          setOver(false)
          upload(Array.from(event.dataTransfer.files))
        }}
      >
        <FolderArtwork />
        <span className="drop-title">{over ? '松开上传' : '拖放文件到此处'}</span>
        <span className="drop-types">DOCX、文字型 PDF<span>·</span>单个文件 ≤ 30 MB</span>
        <span className="button primary"><Upload size={17} />选择文件</span>
      </button>
    </>
  )
}

function fileSize(bytes) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / 1024 / 1024).toFixed(1) + ' MB'
}
const dateFormat = new Intl.DateTimeFormat('sv-SE', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
})

function DocumentStatus({ entry }) {
  if (entry.status === 'ready') return <span className="state ready"><Check size={14}/>已就绪</span>
  if (entry.status === 'failed') return <span className="state failed"><AlertCircle size={14}/>{entry.error || '处理失败'}</span>
  if (entry.status === 'queued') return <span className="state queued">排队中</span>
  return (
    <span className="state working">
      <LoaderCircle size={14} className="spin"/>
      {entry.status === 'uploading' ? '上传中' : '处理中 ' + entry.progress + '%'}
    </span>
  )
}

function DocumentsPage({ library }) {
  const { documents, incoming, upload, uploadErrors, clearUploads, ready, connected } = library
  const records = incoming.map(({ file, key }) => ({
    id: key, filename: file.name, size_bytes: file.size, status: 'uploading',
  })).concat(documents)
  return (
    <main className="frame library">
      <h1>上传文档</h1>
      <DropZone upload={upload}/>
      <Notice messages={uploadErrors} dismiss={clearUploads}/>
      <div className="list-heading">
        <h2>文档列表 <span className="count">{records.length}</span></h2>
        {ready > 0 && <Link href="/ask" className="text-link">开始问答<ArrowUpRight size={16}/></Link>}
      </div>
      <div className="file-table">
        <table aria-label="文档列表">
          <thead>
            <tr><th>文件名</th><th>大小</th><th>上传时间</th><th>状态</th></tr>
          </thead>
          <tbody>
            {records.map((record) => (
              <tr key={record.id}>
                <td><div className="file-name">
                  <FileIcon pdf={/\.pdf$/i.test(record.filename)}/>
                  <span>{record.filename}</span>
                </div></td>
                <td>{fileSize(record.size_bytes)}</td>
                <td>{record.created_at ? dateFormat.format(new Date(record.created_at)) : '·'}</td>
                <td><DocumentStatus entry={record}/></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!records.length && (
          <div className="table-empty" role="status">
            {connected === null ? <LoaderCircle className="spin"/> : <Inbox size={32} strokeWidth={1.5}/>}
            {connected === null ? '加载中…' : connected ? '暂无文档' : '连接中断'}
          </div>
        )}
      </div>
    </main>
  )
}

function App() {
  const library = useLibrary()
  const [chat, setChat] = useState(isChat)
  useEffect(() => {
    function sync() { setChat(isChat()) }
    window.addEventListener('popstate', sync)
    return () => window.removeEventListener('popstate', sync)
  }, [])
  useEffect(() => {
    document.title = '拾页 · ' + (chat ? 'AI 问答' : '文档库')
  }, [chat])
  return (
    <>
      <Header chat={chat} connected={chat ? library.chatConnected : library.connected} />
      {chat ? <QuestionPage library={library}/> : <DocumentsPage library={library}/>}
    </>
  )
}

createRoot(document.getElementById('root')).render(<App />)
