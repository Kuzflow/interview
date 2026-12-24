import React from 'react'

export function FileIcon({ pdf }) {
  return (
    <svg className="file-icon" viewBox="0 0 34 38" fill="none" aria-hidden="true">
      <path d="M7 1h15l9 9v23a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V5a4 4 0 0 1 4-4Z" fill={pdf ? '#FFF1EF' : '#EDF4FF'} />
      <path d="M22 1v6a3 3 0 0 0 3 3h6" fill={pdf ? '#FFBCB6' : '#AAC9FF'} />
      <rect y="16" width="29" height="14" rx="3" fill={pdf ? '#EC6659' : '#3C78EC'} />
      <text x="14.5" y="26" textAnchor="middle" fontFamily="Arial,sans-serif" fontSize={pdf ? 9 : 8} letterSpacing=".2" fontWeight="bold" fill="white">{pdf ? 'PDF' : 'DOCX'}</text>
    </svg>
  )
}

export function FolderArtwork() {
  return (
    <svg viewBox="0 0 244 140" fill="none" aria-hidden="true" className="folder-art">
      <defs>
        <linearGradient id="back" x2=".3" y2="1">
          <stop stopColor="#75ACFF" />
          <stop offset="1" stopColor="#2057DC" />
        </linearGradient>
        <linearGradient id="cover" x1=".5" y1="0" x2=".4" y2="1">
          <stop stopColor="#87BCFF" />
          <stop offset=".46" stopColor="#5798FF" />
          <stop offset="1" stopColor="#3675F7" />
        </linearGradient>
        <linearGradient id="paper" x2=".2" y2="1">
          <stop stopColor="#fff" />
          <stop offset=".6" stopColor="#FDFFFF" />
          <stop offset="1" stopColor="#C2D9FF" />
        </linearGradient>
        <filter id="paper-shadow" x="-40%" y="-40%" width="180%" height="200%">
          <feDropShadow dx="0" dy="2" stdDeviation="3" floodColor="#355FBB" floodOpacity=".16" />
        </filter>
        <filter id="floor" x="-80%" y="-200%" width="260%" height="500%">
          <feGaussianBlur stdDeviation="5"/>
        </filter>
      </defs>
      <ellipse cx="122" cy="123" rx="65" ry="5" fill="#416EE2" opacity=".3" filter="url(#floor)"/>
      <g fill="#80ABFF">
        <path d="M38 26q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9Z"/>
        <path d="M200 87q1 6 7 7-6 1-7 7-1-6-7-7 6-1 7-7Z"/>
        <circle cx="24" cy="82" r="2.5" opacity=".66"/>
        <circle cx="200" cy="45" r="2.8" opacity=".6"/>
        <circle cx="46" cy="105" r="1.7" opacity=".65"/>
      </g>
      <path d="M50 54q-1-10 9-10h33q6 0 10 4l5 5h77q10 0 9 10l-7 50q-1 9-11 9H69q-10 0-11-9Z" fill="url(#back)" />
      <g className="paper-left">
        <g transform="rotate(-13 98 68)" filter="url(#paper-shadow)">
          <path d="M69 27q0-7 7-7h40l15 15v65H69Z" fill="url(#paper)" stroke="#D6E2FE"/>
          <path d="M116 20v10q0 5 5 5h10" fill="#D8E6FF"/>
          <rect x="61" y="32" width="38" height="20" rx="4" fill="#FF695C" />
          <text x="80" y="46" textAnchor="middle" fontFamily="Arial,sans-serif" fontWeight="bold" fontSize="12" fill="#fff">PDF</text>
          <path d="M79 61h32M79 70h25" stroke="#CFDDF8" strokeWidth="4" strokeLinecap="round"/>
        </g>
      </g>
      <g className="paper-right">
        <g transform="rotate(12 145 58)" filter="url(#paper-shadow)">
          <path d="M113 17q0-7 7-7h42l16 16v68h-65Z" fill="url(#paper)" stroke="#D6E2FE" />
          <path d="M162 10v11q0 5 5 5h11" fill="#CEDFFF"/>
          <rect x="123" y="26" width="43" height="20" rx="4" fill="#387AFF" />
          <text x="144.5" y="40" textAnchor="middle" fontFamily="Arial,sans-serif" fontWeight="bold" fontSize="11" fill="#fff">DOCX</text>
          <path d="M125 56h40M125 65h30" stroke="#CDDEF9" strokeWidth="4" strokeLinecap="round"/>
        </g>
      </g>
      <path d="M52 75q-2-10 8-10h124q10 0 8 10l-7 40q-1.5 9-11 9H70q-9.5 0-11-9Z" fill="url(#cover)" stroke="#598CF0" strokeWidth=".7"/>
      <path d="M53 73q0-7 8-7h122q8 0 8 7" stroke="#BEDEFF" strokeWidth="2" strokeLinecap="round"/>
      <path d="M122 105V83m-10 10 10-10 10 10" stroke="white" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
  )
}

export function ChatArtwork() {
  return (
    <svg viewBox="0 0 180 134" fill="none" aria-hidden="true" className="chat-art">
      <defs>
        <linearGradient id="bubble" x1=".3" y1="0" x2=".7" y2="1">
          <stop stopColor="#83B7FF" />
          <stop offset="1" stopColor="#286AF5" />
        </linearGradient>
      </defs>
      <path d="M32 34q0-16 16-16h55q16 0 16 16v32q0 16-16 16H64L47 94q-4 3-4-2V82q-11-3-11-16Z" fill="#DCEAFF" stroke="#C3DCFF" transform="rotate(-9 76 56)"/>
      <path d="M49 40h43M49 52h26" stroke="#fff" strokeLinecap="round" strokeWidth="5" transform="rotate(-9 76 56)"/>
      <path d="M64 65q0-19 19-19h48q19 0 19 19v27q0 14-14 18v10q0 4-4 2l-18-12H83q-19 0-19-19Z" fill="url(#bubble)" transform="rotate(6 106 78)"/>
      <path d="M106 58q2 17 19 20-17 3-19 20-3-17-20-20 17-3 20-20Z" fill="white"/>
      <path d="M147 15q1 9 10 10-9 1-10 10-1-9-10-10 9-1 10-10Z" fill="#83AEFF"/>
      <circle cx="19" cy="68" r="2.8" fill="#9DC3FF" />
      <circle cx="161" cy="95" r="2.2" fill="#7EAAFF" />
    </svg>
  )
}
