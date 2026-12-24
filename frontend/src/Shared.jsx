import React from 'react'
import { AlertCircle, X } from 'lucide-react'

export function Link({ href, children, ...props }) {
  function navigate(event) {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    if (location.pathname === href) return
    history.pushState(null, '', href)
    window.dispatchEvent(new PopStateEvent('popstate'))
    window.scrollTo(0, 0)
  }
  return <a href={href} onClick={navigate} {...props}>{children}</a>
}

export function Notice({ messages, dismiss }) {
  if (!messages.length) return null
  return (
    <div className="notice" role="alert">
      <AlertCircle size={18} />
      <div>{messages.map((message, index) => <div key={index}>{message}</div>)}</div>
      <button type="button" aria-label="关闭" onClick={dismiss}><X size={17}/></button>
    </div>
  )
}

