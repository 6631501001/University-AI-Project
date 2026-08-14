import { useEffect, useMemo, useRef, useState } from 'react'
import './style.css'
import LoginPage from './LoginPage'

const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

export default function App() {
  const [isLoggedIn, setIsLoggedIn] = useState(false)
  const [messages, setMessages] = useState([])
  const [sessions, setSessions] = useState([])
  const [input, setInput] = useState('')
  const [userRole, setUserRole] = useState('student')
  const [studentId, setStudentId] = useState('')
  const [advisorId, setAdvisorId] = useState('')
  const [sessionId, setSessionId] = useState('')
  const [userName, setUserName] = useState('')
  const [language, setLanguage] = useState('en')
  const [loading, setLoading] = useState(false)
  const [uploadMessage, setUploadMessage] = useState('')
  const [documents, setDocuments] = useState([])
  const [uploading, setUploading] = useState(false)
  const [selectedDocument, setSelectedDocument] = useState(null)
  const [documentLoading, setDocumentLoading] = useState(false)
  const [tablePageDocument, setTablePageDocument] = useState(null)
  const [activeTableTab, setActiveTableTab] = useState('ai')
  const [tableSearch, setTableSearch] = useState('')
  const [advisorSubjects, setAdvisorSubjects] = useState([])
  const [selectedSubjectCode, setSelectedSubjectCode] = useState('')
  const [storageTarget, setStorageTarget] = useState('postgres')
  const [learningMemoryCount, setLearningMemoryCount] = useState(0)
  const messagesEndRef = useRef(null)

  const identityParams = useMemo(() => new URLSearchParams({
    user_role: userRole,
    requester_student_id: studentId || '',
    requester_advisor_id: advisorId || ''
  }), [userRole, studentId, advisorId])

  const handleLogin = (loginData) => {
    setUserRole(loginData.role)
    setStudentId(loginData.studentId || '')
    setAdvisorId(loginData.advisorId || '')
    setSessionId(loginData.sessionId || '')
    setUserName(loginData.name || '')
    setIsLoggedIn(true)
  }

  const handleLogout = () => {
    setIsLoggedIn(false)
    setMessages([])
    setSessions([])
    setInput('')
    setStudentId('')
    setAdvisorId('')
    setSessionId('')
    setUserName('')
    setDocuments([])
    setTablePageDocument(null)
    setSelectedDocument(null)
    setActiveTableTab('ai')
    setTableSearch('')
    setUploadMessage('')
    setAdvisorSubjects([])
    setSelectedSubjectCode('')
    setStorageTarget('postgres')
    setLearningMemoryCount(0)
  }

  const refreshSessions = async () => {
    const res = await fetch(`${API_BASE}/chat/sessions?${identityParams.toString()}`)
    const data = await res.json()
    if (data.success) {
      setSessions(data.sessions || [])
      if (!sessionId && data.active_session_id) {
        setSessionId(data.active_session_id)
        await loadHistory(data.active_session_id)
      }
    }
  }

  const loadHistory = async (sid = sessionId) => {
    const params = new URLSearchParams(identityParams)
    params.set('session_id', sid || '')
    const res = await fetch(`${API_BASE}/chat/history?${params.toString()}`)
    const data = await res.json()
    if (data.success) {
      setSessionId(data.session_id)
      setMessages(data.messages || [])
    }
  }

  const createNewChat = async () => {
    const formData = new FormData()
    formData.append('user_role', userRole)
    if (studentId) formData.append('requester_student_id', studentId)
    if (advisorId) formData.append('requester_advisor_id', advisorId)

    const res = await fetch(`${API_BASE}/chat/sessions/new`, { method: 'POST', body: formData })
    const data = await res.json()
    if (data.success) {
      setSessionId(data.session_id)
      setMessages([])
      await refreshSessions()
      await loadLearningMemories().catch(() => {})
    }
  }

  const deleteChatSession = async (sid, e) => {
    e.stopPropagation()
    if (!sid) return
    if (!window.confirm('Delete this chat history?')) return

    const params = new URLSearchParams(identityParams)
    try {
      const res = await fetch(`${API_BASE}/chat/sessions/${sid}?${params.toString()}`, { method: 'DELETE' })
      const data = await res.json()
      if (!res.ok || !data.success) {
        alert(data.detail || 'Could not delete chat history')
        return
      }
      setSessions(prev => prev.filter(item => item.session_id !== sid))
      if (sid === sessionId) {
        setSessionId('')
        setMessages([])
      }
      await refreshSessions()
    } catch (err) {
      alert(`Delete error: ${err.message}`)
    }
  }

  useEffect(() => {
    if (!isLoggedIn) return
    refreshSessions().catch(() => {})
    if (userRole === 'admin' || userRole === 'advisor' || userRole === 'student') {
      loadDocuments().catch(() => {})
      loadLearningMemories().catch(() => {})
    }
    if (userRole === 'advisor') loadAdvisorSubjects().catch(() => {})
  }, [isLoggedIn, identityParams])

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, loading])

  const askQuick = (text) => {
    setInput(text)
    setTimeout(() => document.querySelector('.message-input')?.focus(), 0)
  }

  const renderMessageContent = (content = '') => {
    const parts = String(content).split(/(https?:\/\/[^\s]+)/g)
    return parts.map((part, index) => {
      if (/^https?:\/\//.test(part)) {
        return <a key={index} href={part} target="_blank" rel="noreferrer" className="message-link">{part}</a>
      }
      return <span key={index}>{part}</span>
    })
  }

  const sendMessage = async (e) => {
    e.preventDefault()
    if (!input.trim()) return

    const userMessage = input.trim()
    setMessages(prev => [...prev, { role: 'user', content: userMessage }])
    setInput('')
    setLoading(true)

    try {
      const res = await fetch(`${API_BASE}/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: userMessage,
          language,
          user_role: userRole,
          requester_student_id: studentId || null,
          requester_advisor_id: advisorId || null,
          session_id: sessionId || null
        })
      })
      const data = await res.json()
      if (data.session_id) setSessionId(data.session_id)
      setMessages(data.history || [...messages, { role: 'assistant', content: data.ai_response || data.detail || 'No response' }])
      await refreshSessions()
      await loadLearningMemories().catch(() => {})
    } catch (error) {
      setMessages(prev => [...prev, { role: 'assistant', content: `Error: ${error.message}` }])
    } finally {
      setLoading(false)
    }
  }

  const uploadKnowledgeFile = async (e) => {
    e.preventDefault()
    const file = e.target.elements.knowledge_file.files[0]
    if (!file) return
    if (userRole === 'student') {
      setUploadMessage('Students can read allowed advisor PDF/Excel files, but cannot upload files.')
      return
    }
    if (userRole === 'advisor' && !selectedSubjectCode) {
      setUploadMessage('Please choose the subject for this advisor file.')
      return
    }

    const formData = new FormData()
    formData.append('file', file)
    formData.append('user_role', userRole)
    formData.append('storage_target', storageTarget)

    let endpoint = `${API_BASE}/admin/documents/upload`
    if (userRole === 'admin') {
      formData.append('uploaded_by', 'ADMIN')
    } else if (userRole === 'advisor') {
      endpoint = `${API_BASE}/advisor/documents/upload`
      formData.append('requester_advisor_id', advisorId)
      formData.append('subject_code', selectedSubjectCode)
      formData.append('uploaded_by', advisorId || 'ADVISOR')
    }

    setUploading(true)
    setUploadMessage('Reading file carefully. PDFs may use OCR; Excel/CSV files are converted into structured rows, columns, and sheet summaries...')
    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        body: formData
      })
      const data = await res.json()
      if (!res.ok) {
        setUploadMessage(data.detail || 'Upload failed')
        return
      }
      const doc = data.document
      setUploadMessage(`Saved ${String(doc.source_type || 'file').toUpperCase()} #${doc.id}${doc.subject_name ? ` for ${doc.subject_name}` : ''} into ${doc.storage_target || storageTarget}. Agent clone: ${doc.cloned_agent_name || data.selected_agent_clone || 'knowledge agent'}. Click View table to inspect the stored information.`)
      await loadDocuments()
      e.target.reset()
    } catch (err) {
      setUploadMessage(`Upload error: ${err.message}`)
    } finally {
      setUploading(false)
    }
  }

  const loadAdvisorSubjects = async () => {
    if (userRole !== 'advisor' || !advisorId) return
    const params = new URLSearchParams({ user_role: 'advisor', requester_advisor_id: advisorId })
    const res = await fetch(`${API_BASE}/advisor/subjects?${params.toString()}`)
    const data = await res.json()
    if (data.success) {
      const subjects = data.subjects || []
      setAdvisorSubjects(subjects)
      if (!selectedSubjectCode && subjects.length) setSelectedSubjectCode(subjects[0].subject_code)
    }
  }

  const loadLearningMemories = async () => {
    const params = new URLSearchParams(identityParams)
    const res = await fetch(`${API_BASE}/ai/learning/memories?${params.toString()}`)
    const data = await res.json()
    if (data.success) setLearningMemoryCount(data.count || 0)
  }

  const loadDocuments = async () => {
    let url = `${API_BASE}/admin/all-documents?user_role=admin`
    if (userRole === 'advisor') {
      const params = new URLSearchParams({ user_role: 'advisor', requester_advisor_id: advisorId || '' })
      url = `${API_BASE}/advisor/documents?${params.toString()}`
    } else if (userRole === 'student') {
      const params = new URLSearchParams({ user_role: 'student', requester_student_id: studentId || '' })
      url = `${API_BASE}/student/documents?${params.toString()}`
    }
    const res = await fetch(url)
    const data = await res.json()
    if (data.success) setDocuments(data.documents || [])
  }


const openDocumentTable = async (doc) => {
  setDocumentLoading(true)
  try {
    setSelectedDocument(doc)
    setTablePageDocument(doc)
    setActiveTableTab('ai')
    setTableSearch('')
  } finally {
    setDocumentLoading(false)
  }
}

  const closeDocumentTable = () => {
    setSelectedDocument(null)
    setTablePageDocument(null)
    setActiveTableTab('ai')
    setTableSearch('')
  }

  const deleteDocument = async (doc, e) => {
    if (e) e.stopPropagation()
    if (!doc || userRole === 'student') return
    if (!window.confirm(`Delete ${doc.filename}?`)) return

    let url = `${API_BASE}/admin/all-documents/${doc.document_scope || 'admin'}/${doc.id}?user_role=admin`
    if (userRole === 'advisor') {
      const params = new URLSearchParams({ user_role: 'advisor', requester_advisor_id: advisorId || '' })
      url = `${API_BASE}/advisor/documents/${doc.id}?${params.toString()}`
    }

    try {
      const res = await fetch(url, { method: 'DELETE' })
      const data = await res.json()
      if (!res.ok || !data.success) {
        setUploadMessage(data.detail || 'Could not delete document')
        return
      }
      if (selectedDocument?.id === doc.id) setSelectedDocument(null)
      if (tablePageDocument?.id === doc.id) setTablePageDocument(null)
      setUploadMessage('Document deleted.')
      await loadDocuments()
    } catch (err) {
      setUploadMessage(`Delete error: ${err.message}`)
    }
  }

  const renderValueList = (title, value) => {
    const items = Array.isArray(value) ? value.filter(Boolean) : (value ? [value] : [])
    if (!items.length) return null
    return (
      <div className="insight-card">
        <h4>{title}</h4>
        <ul>{items.map((item, idx) => <li key={idx}>{String(item)}</li>)}</ul>
      </div>
    )
  }

  const renderDocumentInsights = (doc) => {
    const table = doc?.conclusion_table || {}
    return (
      <div className="document-insights">
        <div className="insight-card insight-wide">
          <h4>Simple summary</h4>
          <p>{table.short_summary || doc.summary || 'No summary stored yet.'}</p>
        </div>
        {(table.clear_conclusion || table.conclusion) && (
          <div className="insight-card insight-wide conclusion-card">
            <h4>Conclusion</h4>
            <p>{table.clear_conclusion || table.conclusion}</p>
          </div>
        )}
        <div className="insight-grid">
          {table.main_topic && renderValueList('Main topic', table.main_topic)}
          {table.document_type && renderValueList('Document type', table.document_type)}
          {table.confidence && renderValueList('AI confidence', table.confidence)}
          {renderValueList('Important dates', table.important_dates)}
          {renderValueList('Key points', table.key_points)}
          {renderValueList('Detailed information', table.detailed_information)}
          {renderValueList('Section notes', table.section_notes)}
          {renderValueList('Important columns', table.important_columns)}
          {renderValueList('Data quality notes', table.data_quality_notes)}
          {renderValueList('Requirements / conditions', table.requirements_or_conditions)}
          {renderValueList('Actions / next steps', table.actions_or_next_steps)}
          {renderValueList('Student takeaways', table.student_takeaways)}
          {renderValueList('Recommended questions', table.recommended_questions)}
          {table.ocr_warning && renderValueList('OCR warning', table.ocr_warning)}
        </div>
      </div>
    )
  }

  const renderTableBlock = (title, description, columns, rows) => {
    const safeRows = Array.isArray(rows) ? rows : []
    const safeColumns = Array.isArray(columns) && columns.length ? columns : ['No', 'Information']
    const query = tableSearch.trim().toLowerCase()
    const filteredRows = query
      ? safeRows.filter(row => safeColumns.some(col => String(row?.[col] ?? '').toLowerCase().includes(query)))
      : safeRows
    if (!safeRows.length) return null
    return (
      <div className="stored-table-block">
        <div className="stored-table-heading">
          <h4>{title}</h4>
          {description && <p>{description}</p>}
          <small>{query ? `${filteredRows.length} matching row(s) from ${safeRows.length} stored row(s)` : `${safeRows.length} stored row(s)`}</small>
        </div>
        <div className="table-scroll">
          {filteredRows.length === 0 ? (
            <div className="empty-docs"><strong>No matching rows.</strong><br />Try a different keyword or clear the search box.</div>
          ) : (
            <table className="knowledge-table">
              <thead>
                <tr>{safeColumns.map(col => <th key={col}>{col}</th>)}</tr>
              </thead>
              <tbody>
                {filteredRows.map((row, idx) => (
                  <tr key={idx}>
                    {safeColumns.map(col => <td key={col}>{String(row?.[col] ?? '')}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    )
  }

  const renderConclusionTable = (doc) => {
    const table = doc?.conclusion_table || {}
    const rows = table.rows || []
    const columns = table.columns || ['No', 'Extracted Information']
    if (!rows.length) {
      return <div className="empty-docs">No AI explanation table rows were stored for this document.</div>
    }
    return renderTableBlock(
      'AI explanation table',
      'This is the AI-made understanding table: summary, key points, and useful explanations.',
      columns,
      rows
    )
  }

  const renderFullStoredDataTable = (doc) => {
    const table = doc?.conclusion_table || {}
    const structured = doc?.structured_data || {}
    const fullTable = table.full_extraction_table || null

    if (fullTable?.rows?.length) {
      return renderTableBlock(
        fullTable.title || 'Full stored extraction table',
        fullTable.description || 'This is the complete stored extraction data, not only the summary.',
        fullTable.columns,
        fullTable.rows
      )
    }

    if (structured?.source_type === 'pdf' && Array.isArray(structured.rows) && structured.rows.length) {
      return renderTableBlock(
        'Full PDF extracted data',
        'Every readable PDF paragraph/chunk stored as table rows.',
        structured.columns,
        structured.rows
      )
    }

    if (structured?.source_type === 'excel' && Array.isArray(structured.sheets) && structured.sheets.length) {
      return (
        <div className="stored-table-block">
          <div className="stored-table-heading">
            <h4>Full spreadsheet stored rows</h4>
            <p>These are the actual spreadsheet rows stored for the Excel/CSV agent.</p>
          </div>
          {structured.sheets.map((sheet, idx) => renderTableBlock(
            `Sheet: ${sheet.sheet_name || idx + 1}`,
            `${sheet.row_count || 0} original row(s), ${sheet.stored_row_count || (sheet.rows || []).length} stored row(s).`,
            sheet.columns,
            sheet.rows
          ))}
        </div>
      )
    }

    return null
  }

  const hasFullStoredData = (doc) => {
    const table = doc?.conclusion_table || {}
    const structured = doc?.structured_data || {}
    return Boolean(
      table.full_extraction_table?.rows?.length ||
      (structured?.source_type === 'pdf' && Array.isArray(structured.rows) && structured.rows.length) ||
      (structured?.source_type === 'excel' && Array.isArray(structured.sheets) && structured.sheets.some(sheet => Array.isArray(sheet.rows) && sheet.rows.length))
    )
  }

  const renderTablePage = (doc) => (
    <div className="table-page-shell">
      <header className="table-page-header">
        <div className="table-page-title">
          <button type="button" className="back-table-button" onClick={closeDocumentTable}>← Back to chat</button>
          <div>
            <p className="eyebrow">Knowledge table page</p>
            <h1>{doc.filename}</h1>
            <p className="table-page-meta">
              Type: {(doc.source_type || 'pdf').toUpperCase()} · Store: {doc.storage_target || 'postgres'} · Agent: {doc.cloned_agent_name || 'knowledge agent'} · Method: {doc.extraction_method || 'unknown'} · Language: {doc.detected_language || 'unknown'} · Status: {(doc.conclusion_table || {}).status || 'stored'}
            </p>
          </div>
        </div>
        <div className="table-page-actions">
          <button type="button" className="ask-doc-button" onClick={() => { closeDocumentTable(); askQuick(`explain ${doc.source_type || 'file'} ${doc.filename}`) }}>Ask AI about this file</button>
          {userRole !== 'student' && <button type="button" className="delete-doc-button" onClick={(e) => deleteDocument(doc, e)}>Delete</button>}
        </div>
      </header>

      <div className="table-page-toolbar">
        <div className="table-tabs">
          <button type="button" className={activeTableTab === 'ai' ? 'active' : ''} onClick={() => setActiveTableTab('ai')}>AI explanation</button>
          <button type="button" className={activeTableTab === 'full' ? 'active' : ''} onClick={() => setActiveTableTab('full')} disabled={!hasFullStoredData(doc)}>Full stored data</button>
          <button type="button" className={activeTableTab === 'insights' ? 'active' : ''} onClick={() => setActiveTableTab('insights')}>Insights</button>
        </div>
        <input
          className="table-search-input"
          value={tableSearch}
          onChange={(e) => setTableSearch(e.target.value)}
          placeholder="Search inside this table/page..."
        />
      </div>

      <main className="table-page-content">
        {activeTableTab === 'ai' && renderConclusionTable(doc)}
        {activeTableTab === 'full' && (renderFullStoredDataTable(doc) || <div className="empty-docs"><strong>No full stored data table found.</strong><br />Upload the file again with the latest version to create full PDF/Excel rows.</div>)}
        {activeTableTab === 'insights' && renderDocumentInsights(doc)}
      </main>
    </div>
  )

  return (
    <>
      {!isLoggedIn ? (
        <LoginPage onLogin={handleLogin} />
      ) : tablePageDocument ? (
        renderTablePage(tablePageDocument)
      ) : (
        <div className="app-shell">
          <aside className="history-sidebar">
            <div className="sidebar-brand">🎓 University AI</div>
            <button className="new-chat-button" onClick={createNewChat}>+ New chat</button>
            <div className="history-title">Chat history</div>
            <div className="history-list">
              {sessions.map(item => (
                <div
                  key={item.session_id}
                  className={`history-row ${item.session_id === sessionId ? 'active' : ''}`}
                >
                  <button
                    className="history-item"
                    onClick={() => loadHistory(item.session_id)}
                    title={item.last_message}
                  >
                    <span className="history-item-title">{item.title || 'New chat'}</span>
                    <span className="history-item-subtitle">{item.last_message || 'No messages yet'}</span>
                  </button>
                  <button
                    type="button"
                    className="history-delete"
                    title="Delete chat"
                    onClick={(e) => deleteChatSession(item.session_id, e)}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
            <button className="logout-button sidebar-logout" onClick={handleLogout}>Logout</button>
          </aside>

          <main className="chat-panel">
            <header className="topbar">
              <div>
                <h1>MCP Agent University Chatbot</h1>
                <div className="config-row">
                  <span className="pill">Role: {userRole}</span>
                  <span className="pill">Name: {userName}</span>
                  {userRole === 'student' && <span className="pill">Student ID: {studentId}</span>}
                  {userRole === 'advisor' && <span className="pill">Advisor ID: {advisorId}</span>}
                </div>
              </div>
              <select value={language} onChange={(e) => setLanguage(e.target.value)} className="language-select">
                <option value="en">English</option>
                <option value="th">Thai</option>
              </select>
            </header>

            <section className="messages">
              {messages.length === 0 ? (
                <div className="welcome-card">
                  <h2>Welcome, {userName || userRole}</h2>
                  <p>Your conversations are saved in PostgreSQL. Use the left sidebar to continue an old chat or start a new one.</p>
                </div>
              ) : (
                messages.map((msg, i) => (
                  <div key={i} className={`message message-${msg.role}`}>
                    <div className="message-bubble">
                      <div className="message-role">{msg.role === 'user' ? 'You' : (userRole === 'admin' ? 'AI Assistant' : 'University AI')}</div>
                      <div className="message-content">{renderMessageContent(msg.content)}</div>
                    </div>
                  </div>
                ))
              )}
              {loading && <div className="message message-assistant"><div className="message-bubble typing-bubble"><span></span>Reading allowed data...</div></div>}
              <div ref={messagesEndRef} />
            </section>

            <form onSubmit={sendMessage} className="chat-form">
              <div className="input-wrap">
                <div className="quick-prompts">
                  {userRole === 'student' && <>
                    <button type="button" onClick={() => askQuick('what is my grade')}>My grades</button>
                    <button type="button" onClick={() => askQuick('what PDF or Excel files can I access?')}>My files</button>
                    <button type="button" onClick={() => askQuick('what is my profile?')}>My profile</button>
                  </>}
                  {userRole === 'advisor' && <>
                    <button type="button" onClick={() => askQuick('show students I teach')}>My students</button>
                    <button type="button" onClick={() => askQuick('what PDF or Excel files have I uploaded?')}>My files</button>
                  </>}
                  {userRole === 'admin' && <>
                    <button type="button" onClick={() => askQuick('explain machine learning simply')}>Normal chat</button>
                    <button type="button" onClick={() => askQuick('list all students')}>Students</button>
                    <button type="button" onClick={() => askQuick('what PDF or Excel files are uploaded?')}>Files</button>
                    <button type="button" onClick={() => askQuick('summarize everything in the university system')}>University overview</button>
                  </>}
                </div>
                <input value={input} onChange={(e) => setInput(e.target.value)} placeholder={userRole === 'admin' ? "Ask anything, or ask the university database/PDF/Excel files..." : "Ask naturally — typos are okay, like 'wht is my gade'..."} disabled={loading} className="message-input" />
              </div>
              <button type="submit" disabled={loading} className="send-button">{loading ? 'Thinking...' : 'Send'}</button>
            </form>
          </main>

          {(userRole === 'admin' || userRole === 'advisor' || userRole === 'student') && (
            <aside className="admin-right-panel">
              <div className="right-panel-header">
                <div>
                  <p className="eyebrow">Knowledge base</p>
                  <h2>{userRole === 'admin' ? 'All University Files' : userRole === 'advisor' ? 'My Subject Files' : 'My Advisor Files'}</h2>
                </div>
                <span className="doc-count">{documents.length}</span>
              </div>
              <p className="panel-help">
                {userRole === 'admin'
                  ? 'Admin can view and delete admin/global and advisor subject PDF/Excel files.'
                  : userRole === 'advisor'
                    ? 'Upload by subject. Only enrolled students can read that subject’s PDF/Excel files.'
                    : 'Only PDF/Excel files from your enrolled subjects appear here.'}
              </p>
              <div className="learning-memory-card">
                <strong>Learning Memory Agent</strong>
                <span>{learningMemoryCount} correction rule{learningMemoryCount === 1 ? '' : 's'} stored</span>
                <small>When you correct the AI, it saves the routing lesson and uses it before the database planner.</small>
              </div>

              {(userRole === 'admin' || userRole === 'advisor') && (
                <form onSubmit={uploadKnowledgeFile} className="upload-card">
                  {userRole === 'advisor' && (
                    <select value={selectedSubjectCode} onChange={(e) => setSelectedSubjectCode(e.target.value)} className="language-select">
                      {advisorSubjects.length === 0 ? (
                        <option value="">No subjects available</option>
                      ) : advisorSubjects.map(subject => (
                        <option key={subject.subject_code} value={subject.subject_code}>{subject.subject_name}</option>
                      ))}
                    </select>
                  )}
                  <select value={storageTarget} onChange={(e) => setStorageTarget(e.target.value)} className="language-select">
                    <option value="postgres">Store in PostgreSQL</option>
                    <option value="mongodb">Store in MongoDB clone</option>
                    <option value="excel">Store in Excel agent store</option>
                  </select>
                  <input name="knowledge_file" type="file" accept="application/pdf,.pdf,.xlsx,.xls,.csv" />
                  <button type="submit" disabled={uploading}>{uploading ? 'Reading file...' : 'Upload PDF / Excel'}</button>
                  <button type="button" onClick={loadDocuments}>Refresh</button>
                </form>
              )}
              {userRole === 'student' && <button type="button" className="view-table-button refresh-docs" onClick={loadDocuments}>Refresh files</button>}
              {uploading && <div className="ocr-progress"><span></span>Scanning/extracting text or spreadsheet rows carefully. Please wait and do not refresh.</div>}
              {uploadMessage && <div className="upload-message">{uploadMessage}</div>}
              <div className="document-list">
                {documents.length === 0 ? (
                  <div className="empty-docs"><strong>No files yet.</strong><br />{userRole === 'student' ? 'When your advisor uploads a PDF/Excel file for your subject, it will show here.' : 'Upload a PDF or Excel file to create a clean searchable knowledge table.'}</div>
                ) : documents.slice(0, 8).map(doc => {
                  const table = doc.conclusion_table || {}
                  return (
                    <article className={`document-card ${doc.document_scope === 'advisor' ? 'advisor-doc' : 'admin-doc'}`} key={doc.global_id || `${doc.document_scope || 'doc'}-${doc.id}`}>
                      <div className="doc-meta">
                        #{doc.id} • {(doc.source_type || 'pdf').toUpperCase()} • {doc.storage_target || 'postgres'} • {doc.cloned_agent_name || 'knowledge agent'} • {doc.document_scope || (doc.subject_name ? 'advisor' : 'admin')} • {doc.subject_name || 'global'}{doc.advisor_id ? ` • ${doc.advisor_id}` : ''} • {doc.detected_language || 'unknown'} • {doc.extraction_method || 'unknown'} • {table.status || 'stored'}
                      </div>
                      <h3>{doc.filename}</h3>
                      <p>{table.short_summary || doc.summary}</p>
                      <div className="doc-actions">
                        <button className="view-table-button" type="button" onClick={() => openDocumentTable(doc)} disabled={documentLoading}>
                          {documentLoading ? 'Opening...' : 'View table page'}
                        </button>
                        <button className="ask-doc-button" type="button" onClick={() => askQuick(`explain ${doc.source_type || 'file'} ${doc.filename}`)}>
                          Ask
                        </button>
                        {userRole !== 'student' && (
                          <button className="delete-doc-button" type="button" onClick={(e) => deleteDocument(doc, e)}>
                            Delete
                          </button>
                        )}
                      </div>
                    </article>
                  )
                })}
              </div>
            </aside>
          )}
        </div>
      )}
    </>
  )
}
