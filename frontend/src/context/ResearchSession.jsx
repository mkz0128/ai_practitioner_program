import { createContext, useContext, useEffect, useMemo, useState } from "react";

const STORAGE_KEY = "auction_research_session_v1";
const ResearchSessionContext = createContext(null);

function loadSession() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "null");
    return {
      messages: Array.isArray(saved?.messages) ? saved.messages.filter((item) => !item.loading) : [],
      conversationId: saved?.conversationId || null,
    };
  } catch {
    return { messages: [], conversationId: null };
  }
}

export function ResearchSessionProvider({ children }) {
  const initial = useMemo(loadSession, []);
  const [messages, setMessages] = useState(initial.messages);
  const [conversationId, setConversationId] = useState(initial.conversationId);

  useEffect(() => {
    const completedMessages = messages.filter((item) => !item.loading);
    sessionStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ messages: completedMessages, conversationId }),
    );
  }, [messages, conversationId]);

  const value = useMemo(() => ({
    messages,
    setMessages,
    conversationId,
    setConversationId,
    resetSession() {
      setMessages([]);
      setConversationId(null);
      sessionStorage.removeItem(STORAGE_KEY);
    },
  }), [messages, conversationId]);

  return (
    <ResearchSessionContext.Provider value={value}>
      {children}
    </ResearchSessionContext.Provider>
  );
}

export function useResearchSession() {
  const value = useContext(ResearchSessionContext);
  if (!value) throw new Error("useResearchSession must be used inside ResearchSessionProvider");
  return value;
}
