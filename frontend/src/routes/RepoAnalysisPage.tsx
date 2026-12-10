import { useEffect, useState, type FormEvent } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { currentUserEmail } from '../api/session'
import { useAnalyzedRepos, useAnalyzeRepo, useChatRepo } from '../api/github'
import { Monogram, PageHead, SideCard } from '../components/ui'
import '../styles/pages.css'

interface ChatMessage {
  role: 'user' | 'assistant'
  text: string
}

function chatStorageKey(username: string, repo: string) {
  return `repo-chat:${currentUserEmail()}:${username}/${repo}`
}

function loadChatHistory(username: string, repo: string): ChatMessage[] {
  try {
    const raw = localStorage.getItem(chatStorageKey(username, repo))
    return raw ? (JSON.parse(raw) as ChatMessage[]) : []
  } catch {
    return []
  }
}

function saveChatHistory(username: string, repo: string, history: ChatMessage[]) {
  try {
    localStorage.setItem(chatStorageKey(username, repo), JSON.stringify(history))
  } catch {
    // localStorage unavailable (private mode, quota) — chat still works for this session, just won't persist
  }
}

export default function RepoAnalysisPage() {
  const [username, setUsername] = useState('')
  const [repo, setRepo] = useState('')
  const [status, setStatus] = useState('')
  const [analyzed, setAnalyzed] = useState(false)
  const [query, setQuery] = useState('')
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([])

  const { data: analyzedRepos } = useAnalyzedRepos()
  const analyzeRepo = useAnalyzeRepo()
  const chatRepo = useChatRepo()

  // Persist this repo's conversation as it grows, so reopening it later restores it.
  useEffect(() => {
    if (analyzed && username && repo) {
      saveChatHistory(username, repo, chatHistory)
    }
  }, [chatHistory, analyzed, username, repo])

  const handleAnalyze = () => {
    if (!username || !repo) return

    const existing = analyzedRepos?.find((r) => r.username === username && r.repo_name === repo)
    if (existing) {
      // Already analyzed — reuse it instead of re-downloading, and restore the saved chat.
      setAnalyzed(true)
      setChatHistory(loadChatHistory(username, repo))
      setStatus(`Already analyzed (${existing.file_count} files, ${new Date(existing.analyzed_at).toLocaleString()}) — resuming your saved chat.`)
      return
    }

    setStatus('Downloading and analyzing repository... This might take a minute depending on repo size.')
    setAnalyzed(false)
    analyzeRepo.mutate({ username, repoName: repo }, {
      onSuccess: (res) => {
        setStatus(`Indexed ${res.files_processed} files.`)
        setAnalyzed(true)
        setChatHistory(loadChatHistory(username, repo))
      },
      onError: (e) => setStatus(`Error: ${e instanceof Error ? e.message : String(e)}`),
    })
  }

  const openFromHistory = (u: string, r: string) => {
    setUsername(u)
    setRepo(r)
    setAnalyzed(true)
    setChatHistory(loadChatHistory(u, r))
    setStatus(`Reusing previous analysis of ${u}/${r} — resuming your saved chat.`)
  }

  const handleChat = (e: FormEvent) => {
    e.preventDefault()
    if (!query.trim()) return

    const userMsg = query
    setChatHistory((prev) => [...prev, { role: 'user', text: userMsg }])
    setQuery('')

    chatRepo.mutate({ username, repoName: repo, query: userMsg }, {
      onSuccess: (res) => setChatHistory((prev) => [...prev, { role: 'assistant', text: res.answer }]),
      onError: (e) => setChatHistory((prev) => [...prev, { role: 'assistant', text: `Error: ${e instanceof Error ? e.message : String(e)}` }]),
    })
  }

  const statusIsError = status.startsWith('Error')

  return (
    <>
      <PageHead
        title="GitHub analysis"
        subtitle="Index a public repository and ask questions about its code."
      />
      <div className="workspace">
        <div>
          <section className="panel">
            <h2>Analyze a repository</h2>
            <p className="hint">Enter the owner and name of a public GitHub repository.</p>
            <div className="repo-form">
              <input className="input-field" aria-label="GitHub username" placeholder="GitHub Username (e.g. torvalds)" value={username} onChange={(e) => setUsername(e.target.value)} />
              <input className="input-field" aria-label="Repository name" placeholder="Repository Name (e.g. linux)" value={repo} onChange={(e) => setRepo(e.target.value)} />
              <button className="primary-button" onClick={handleAnalyze} disabled={analyzeRepo.isPending}>Analyze repository</button>
            </div>
            {status && <div className={`repo-status ${statusIsError ? 'error-box' : 'hint'}`} role="status">{status}</div>}
          </section>

          {analyzed && (
            <section className="panel">
              <h2>Chat with {username}/{repo}</h2>
              <div className="chat-log">
                {chatHistory.length === 0 && <p className="hint">Ask a question about the code.</p>}
                {chatHistory.map((msg, i) => (
                  <div key={i} className={`chat-msg ${msg.role}`}>
                    <ReactMarkdown
                      remarkPlugins={[remarkGfm]}
                      components={{
                        code: ({ className, ...props }) =>
                          className?.includes('language-')
                            ? <code className={`code-block ${className ?? ''}`} {...props} />
                            : <code className="code-inline" {...props} />,
                      }}
                    >
                      {msg.text}
                    </ReactMarkdown>
                  </div>
                ))}
                {chatRepo.isPending && <div className="hint">Thinking...</div>}
              </div>
              <form className="chat-form" onSubmit={handleChat}>
                <input
                  className="input-field" value={query} aria-label="Question about the code"
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="e.g. Where is the database connection setup?"
                  disabled={chatRepo.isPending}
                />
                <button className="primary-button" type="submit" disabled={chatRepo.isPending || !query.trim()}>Send</button>
              </form>
            </section>
          )}
        </div>

        <aside>
          {analyzedRepos && analyzedRepos.length > 0 && (
            <SideCard title="Already analyzed" aside={analyzedRepos.length}>
              <div className="feed">
                {analyzedRepos.map((r) => (
                  <button type="button" className="feed-item" key={`${r.username}/${r.repo_name}`}
                    onClick={() => openFromHistory(r.username, r.repo_name)}>
                    <Monogram text={r.username} small />
                    <span style={{ minWidth: 0 }}>
                      <span className="feed-title" style={{ display: 'block' }}>{r.username}/{r.repo_name}</span>
                      <span className="feed-sub" style={{ display: 'block' }}>{r.file_count} files indexed</span>
                    </span>
                    <span className="feed-time" title={new Date(r.analyzed_at).toLocaleString()}>
                      {new Date(r.analyzed_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}
                    </span>
                  </button>
                ))}
              </div>
            </SideCard>
          )}
          <SideCard title="How it works">
            <ol className="how-list">
              {[
                'Downloads the repository from GitHub as a zip.',
                'Skips images, archives and lock files, up to 2,000 files.',
                'Splits each file into 1,000-character chunks and indexes them.',
                'Answers each question from the 5 most relevant chunks.',
              ].map((t, i) => <li key={i}><span className="step-num">0{i + 1}</span><span>{t}</span></li>)}
            </ol>
          </SideCard>
        </aside>
      </div>
    </>
  )
}
