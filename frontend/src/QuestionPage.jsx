import React, { memo, useLayoutEffect, useRef } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ArrowUp, ChevronDown, CircleAlert, FileText, Files, LoaderCircle, Upload } from 'lucide-react'
import { ChatArtwork } from './Artwork'
import { Link, Notice } from './Shared'

const limit = 2000

const Prose = memo(function Prose({ text }) {
  return (
    <div className="prose">
      <Markdown remarkPlugins={[remarkGfm]} skipHtml components={{
        img: () => null,
        a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
      }}>{text}</Markdown>
    </div>
  )
})

function Response({ record }) {
  if (record.status === 'failed') {
    return <div className="failed"><CircleAlert size={16}/>{record.error || '回答失败'}</div>
  }
  if (record.status !== 'ready') {
    return (
      <div className="working" role="status">
        <LoaderCircle size={16} className="spin"/>
        {record.status === 'queued' ? '排队中' : '生成中 ' + record.progress + '%'}
      </div>
    )
  }
  return (
    <>
      <Prose text={record.answer || '-'}/>
      {!!record.sources?.length && (
        <details className="sources">
          <summary><FileText size={15}/>参考片段 · {record.sources.length}<ChevronDown size={14}/></summary>
          {record.sources.map((source, index) => (
            <blockquote key={index}>
              <strong>{source.filename}</strong>
              <p>{source.excerpt}</p>
            </blockquote>
          ))}
        </details>
      )}
    </>
  )
}

function EmptyChat({ ready, processing, connected }) {
  if (connected === null) return <div className="chat-empty"><LoaderCircle className="spin"/></div>
  return (
    <div className="chat-empty">
      <ChatArtwork/>
      {!connected ? '连接中断' : ready ? '向文档提问' : (
        <>
          {processing ? '文档处理中' : '暂无可用文档'}
          <Link href="/" className="button primary">
            {processing ? <><Files size={17}/>查看文档</> : <><Upload size={17}/>上传文档</>}
          </Link>
        </>
      )}
    </div>
  )
}

export function QuestionPage({ library }) {
  const { ready, chatConnected, questions, ask, posting, clearQuestion, questionError, draft, setDraft } = library
  const viewport = useRef(null)
  const input = useRef(null)
  const follow = useRef(true)
  const enabled = Boolean(chatConnected && ready && !posting)

  useLayoutEffect(() => {
    const panel = viewport.current
    if (follow.current) panel.scrollTop = panel.scrollHeight
  }, [questions])
  useLayoutEffect(() => {
    const field = input.current
    field.style.height = 'auto'
    field.style.height = field.scrollHeight + 'px'
  }, [draft])

  async function submit(event) {
    event.preventDefault()
    if (!enabled || !draft.trim()) return
    if (await ask(draft.trim())) {
      follow.current = true
      requestAnimationFrame(() => input.current?.focus())
    }
  }

  function onKeyDown(event) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return
    event.preventDefault()
    if (!event.repeat) event.currentTarget.form.requestSubmit()
  }

  return (
    <main className="frame questions">
      <h1>AI 问答</h1>
      <div className="chat-panel">
        <div className="dialogue" ref={viewport} onScroll={(event) => {
          const panel = event.currentTarget
          follow.current = panel.scrollHeight - panel.clientHeight - panel.scrollTop < 70
        }}>
          {!questions.length ? <EmptyChat {...library} connected={chatConnected}/> : (
            <div className="history" role="log" aria-label="问答记录">
              {[...questions].reverse().map((record) => (
                <article key={record.id}>
                  <div className="question">{record.question}</div>
                  <div className="reply"><Response record={record}/></div>
                </article>
              ))}
            </div>
          )}
        </div>
        <div className="compose-area">
          <Notice messages={questionError ? [questionError] : []} dismiss={clearQuestion}/>
          <form className="composer" onSubmit={submit}>
            <textarea rows={1} maxLength={limit} aria-label="问题" placeholder={enabled ? '输入问题' : ''}
              ref={input} disabled={!enabled} value={draft} onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}/>
            <div className="composer-bar">
              <Link href="/" className="corpus"><Files size={15}/>{ready} 份可用文档</Link>
              {draft.length >= 1600 && <span className="char-count">{draft.length} / {limit}</span>}
              <button className="send" type="submit" aria-label="发送问题" disabled={!enabled || !draft.trim()}>
                {posting ? <LoaderCircle size={19} className="spin"/> : <ArrowUp size={21}/>}
              </button>
            </div>
          </form>
        </div>
      </div>
    </main>
  )
}
