import { useCallback, useEffect, useState } from 'react'
import { Check, X, Trash2, RefreshCw, UserCheck, Clock } from 'lucide-react'
import { getApiBase } from '../../api/client'

// Who may talk to Luna on Telegram, WhatsApp, Signal, Discord and Slack.
// Strangers get a 6-character code; approving it gives them their own guest agent.

type Pending = { code: string; key: string; display: string; created: number }
type Guest = { key: string; display?: string; approved?: number }

const CHANNEL_LABEL: Record<string, string> = {
  telegram: 'Telegram', whatsapp: 'WhatsApp', signal: 'Signal', discord: 'Discord', slack: 'Slack',
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${getApiBase()}/api/channel-access${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init.headers },
  })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(body?.detail || `${res.status} ${res.statusText}`)
  return body as T
}

function channelOf(key: string) {
  const name = key.split(':')[0]
  return CHANNEL_LABEL[name] ?? name
}

function ago(seconds: number) {
  const mins = Math.max(0, Math.round((Date.now() / 1000 - seconds) / 60))
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins} min ago`
  const hours = Math.round(mins / 60)
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`
}

export function ChannelAccessTab() {
  const [pending, setPending] = useState<Pending[]>([])
  const [guests, setGuests] = useState<Guest[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const data = await call<{ pending: Pending[]; approved: Guest[] }>('')
      setPending(data.pending)
      setGuests(data.approved)
    } catch (e: any) {
      setMessage({ ok: false, text: `Couldn't load requests: ${e.message}` })
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
    const timer = setInterval(load, 15000)     // new requests show up without a refresh
    return () => clearInterval(timer)
  }, [load])

  const act = async (id: string, run: () => Promise<unknown>, done: string) => {
    setBusy(id)
    setMessage(null)
    try {
      await run()
      setMessage({ ok: true, text: done })
      await load()
    } catch (e: any) {
      setMessage({ ok: false, text: e.message })
    } finally {
      setBusy('')
    }
  }

  const approve = (p: Pending) => act(p.code,
    () => call('/approve', { method: 'POST', body: JSON.stringify({ code: p.code }) }),
    `Approved ${p.display || p.key}. They now have their own guest agent.`)

  const deny = (p: Pending) => act(p.code,
    () => call('/deny', { method: 'POST', body: JSON.stringify({ code: p.code }) }),
    `Denied ${p.display || p.key}.`)

  const remove = (g: Guest) => {
    if (!window.confirm(`Remove ${g.display || g.key}? Their chat history and notes are deleted.`)) return
    act(g.key, () => call(`/guests/${encodeURIComponent(g.key)}`, { method: 'DELETE' }),
      `Removed ${g.display || g.key} and deleted their history.`)
  }

  return (
    <div className="max-w-2xl space-y-6">
      <div className="flex items-start justify-between gap-4">
        <p className="text-[12px] text-luna-dim leading-relaxed">
          People who message Luna on a chat app get a pairing code. Approve it here and they get their own
          guest agent: web search, notes and sandboxed code only, with no access to your memory, chats or accounts.
        </p>
        <button onClick={load} disabled={loading}
          className="flex items-center gap-1.5 text-xs text-luna-dim hover:text-luna-text shrink-0 disabled:opacity-50">
          <RefreshCw size={12} className={loading ? 'animate-spin' : ''} /> Refresh
        </button>
      </div>

      {message && (
        <p className={`text-xs ${message.ok ? 'text-green-400' : 'text-red-400'}`}>{message.text}</p>
      )}

      <section className="space-y-2">
        <h3 className="text-luna-text text-sm font-medium border-b border-luna-border pb-1.5 flex items-center gap-2">
          <Clock size={13} className="text-luna-dim" /> Waiting for approval
        </h3>
        {pending.length === 0 && !loading && (
          <p className="text-[12px] text-luna-dim py-2">No requests. Codes expire after an hour.</p>
        )}
        {pending.map(p => (
          <div key={p.code}
            className="flex items-center justify-between gap-3 py-2.5 px-4 rounded-xl bg-luna-card border border-luna-border">
            <div className="min-w-0">
              <p className="text-sm text-luna-text truncate">{p.display || p.key}</p>
              <p className="text-[11px] text-luna-dim">
                {channelOf(p.key)} · <span className="font-mono tracking-wider text-luna-muted">{p.code}</span> · {ago(p.created)}
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button onClick={() => approve(p)} disabled={busy === p.code}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-luna-primary/20 border border-luna-primary/40 text-luna-accent text-xs hover:bg-luna-primary/30 disabled:opacity-50">
                <Check size={12} /> Approve
              </button>
              <button onClick={() => deny(p)} disabled={busy === p.code}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-luna-border text-luna-dim text-xs hover:text-luna-text disabled:opacity-50">
                <X size={12} /> Deny
              </button>
            </div>
          </div>
        ))}
      </section>

      <section className="space-y-2">
        <h3 className="text-luna-text text-sm font-medium border-b border-luna-border pb-1.5 flex items-center gap-2">
          <UserCheck size={13} className="text-luna-dim" /> Approved guests
        </h3>
        {guests.length === 0 && !loading && (
          <p className="text-[12px] text-luna-dim py-2">Nobody yet.</p>
        )}
        {guests.map(g => (
          <div key={g.key}
            className="flex items-center justify-between gap-3 py-2.5 px-4 rounded-xl bg-luna-card border border-luna-border">
            <div className="min-w-0">
              <p className="text-sm text-luna-text truncate">{g.display || g.key}</p>
              <p className="text-[11px] text-luna-dim">
                {channelOf(g.key)}{g.approved ? ` · approved ${ago(g.approved)}` : ''}
              </p>
            </div>
            <button onClick={() => remove(g)} disabled={busy === g.key} title="Remove and delete their history"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-luna-border text-luna-dim text-xs hover:text-red-400 hover:border-red-400/40 disabled:opacity-50">
              <Trash2 size={12} /> Remove
            </button>
          </div>
        ))}
      </section>

      <p className="text-[11px] text-luna-dim">
        You can also reply <span className="font-mono">approve CODE</span> from your own account on any chat app,
        or run <span className="font-mono">luna pairing approve CODE</span>.
      </p>
    </div>
  )
}
