import React, { useState, useRef, useEffect } from 'react';
import { Bot, Send, RefreshCw, Trash2, Wrench } from 'lucide-react';
import { sendChatMessage } from '../api/chatApi';
import { useToast } from '../components/Toast';
import './Chat.css';

const SUGGESTIONS = [
  'List all available rooms',
  'What is the current occupancy?',
  'Show the housekeeping queue',
  'Show all pending guest requests',
];

function Chat() {
  const toast = useToast();
  // Each entry: { role: 'user'|'assistant', content: string, tools: string[] }
  const [messages, setMessages] = useState([]);
  const [input, setInput]       = useState('');
  const [loading, setLoading]   = useState(false);
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  async function handleSend(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text || loading) return;

    // Snapshot before mutation so we can restore exactly on error.
    const snapshot = messages;
    const history  = messages.map(({ role, content }) => ({ role, content }));

    setMessages(prev => [...prev, { role: 'user', content: text, tools: [] }]);
    setInput('');
    setLoading(true);

    try {
      const res         = await sendChatMessage(text, history);
      const replyText   = res?.data?.response;
      const toolsCalled = Array.isArray(res?.data?.tools_called)
        ? res.data.tools_called
        : [];

      if (typeof replyText !== 'string') {
        throw new Error('Unexpected response shape from server.');
      }

      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: replyText || 'Action completed.', tools: toolsCalled },
      ]);
    } catch (err) {
      const detail =
        err?.response?.data?.detail ||
        err?.response?.data?.message ||
        err?.message ||
        'Chat service unavailable.';
      // Keep the user message visible; show the error as an assistant reply
      // so the conversation history stays intact for the next message.
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: `Sorry, I ran into a problem: ${detail}`, tools: [] },
      ]);
    } finally {
      setLoading(false);
    }
  }

  function handleKeyDown(e) {
    // Enter sends; Shift+Enter inserts a newline.
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend(e);
    }
  }

  return (
    <div className="chat-page">
      <div className="page-hero">
        <div className="page-hero-inner">
          <div className="page-hero-eyebrow"><Bot size={12} /> AI Assistant</div>
          <h1>Hotel AI Agent</h1>
          <p>Ask anything — the agent can check rooms, manage reservations, update housekeeping and more.</p>
        </div>
      </div>

      <div className="chat-body">
        <div className="card chat-card fade-up">

          {/* Header */}
          <div className="chat-card-header">
            <div className="chat-card-title">
              <Bot size={17} color="#0070CC" />
              AI Agent Chat
            </div>
            {messages.length > 0 && (
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => { setMessages([]); setInput(''); }}
              >
                <Trash2 size={13} /> Clear
              </button>
            )}
          </div>

          {/* Message list */}
          <div className="chat-messages">
            {messages.length === 0 && !loading && (
              <div className="chat-empty">
                <Bot size={40} color="#D0D8E8" />
                <p>Ask the AI agent to manage hotel operations.</p>
                <div className="chat-suggestions">
                  {SUGGESTIONS.map(s => (
                    <button
                      key={s}
                      className="suggestion-chip"
                      onClick={() => setInput(s)}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((msg, i) => (
              <div key={i} className={`chat-message ${msg.role}`}>
                {msg.role === 'assistant' && (
                  <div className="chat-avatar"><Bot size={14} /></div>
                )}
                <div className="chat-message-body">
                  <div className="chat-bubble">{msg.content}</div>
                  {msg.tools?.length > 0 && (
                    <div className="chat-tools">
                      <Wrench size={10} />
                      {msg.tools.map(t => (
                        <span key={t} className="tool-chip">{t}</span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}

            {/* Typing indicator while waiting */}
            {loading && (
              <div className="chat-message assistant">
                <div className="chat-avatar"><Bot size={14} /></div>
                <div className="chat-message-body">
                  <div className="chat-bubble chat-typing">
                    <span /><span /><span />
                  </div>
                </div>
              </div>
            )}

            <div ref={bottomRef} />
          </div>

          {/* Input bar */}
          <form className="chat-input-area" onSubmit={handleSend}>
            <textarea
              className="chat-input"
              placeholder="Ask the agent… (Enter to send, Shift+Enter for newline)"
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              rows={1}
              disabled={loading}
            />
            <button
              type="submit"
              className="btn btn-primary chat-send-btn"
              disabled={!input.trim() || loading}
            >
              {loading
                ? <RefreshCw size={15} className="spin" />
                : <Send size={15} />}
            </button>
          </form>

        </div>
      </div>
    </div>
  );
}

export default Chat;
