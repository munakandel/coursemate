import { useEffect, useRef } from 'react'

// Conversations in a drawer that slides in from the left, opened from the top bar.
export default function ChatsDrawer({ open, onClose, conversations, activeId, onSelect, onNew, onDelete }) {
    const closeRef = useRef(null)
    // Opened: move focus into the drawer, so keyboard users land in the list.
    useEffect(() => { if (open) closeRef.current?.focus() }, [open])

    return (
        <>
            {open && <div className="chats-backdrop" onClick={onClose} />}
            <aside className={`chats-drawer ${open ? 'open' : ''}`} aria-label="Conversations" aria-hidden={!open}>
                <div className="chats-drawer-head">
                    <h2>Conversations</h2>
                    <button className="small-btn" onClick={onNew}>+ New</button>
                    <button ref={closeRef} className="chats-close" onClick={onClose} aria-label="Close conversations">×</button>
                </div>
                <div className="chats-drawer-list">
                    {conversations.map((conversation) => (
                        <div className="conversation-row" key={conversation.id}>
                            <button
                                className={`conversation-item ${activeId === conversation.id ? 'active' : ''}`}
                                onClick={() => onSelect(conversation.id)}
                            >
                                <span>{conversation.title}</span>
                                <small>{conversation.message_count || 0} messages · {conversation.card_count || 0} cards</small>
                            </button>
                            <button
                                className="conversation-delete"
                                onClick={() => onDelete(conversation.id)}
                                title="Delete this chat"
                                aria-label={`Delete chat ${conversation.title}`}
                            >
                                ×
                            </button>
                        </div>
                    ))}
                </div>
            </aside>
        </>
    )
}