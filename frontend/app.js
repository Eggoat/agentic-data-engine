let currentSessionId = null;
const chatWindow = document.getElementById("chat-window");
const chatInput = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const sessionsList = document.getElementById("session-list");
const refreshSessionsBtn = document.getElementById("refresh-sessions");

// Utility function to format timestamps nicely
function formatTime(timeStr) {
  if (!timeStr) return "";
  try {
    const date = new Date(timeStr);
    
    // Check if date is invalid
    if (isNaN(date.getTime())) {
      return timeStr;
    }
    
    const now = new Date();
    const diffMs = now - date;
    const diffSecs = Math.floor(diffMs / 1000);
    const diffMins = Math.floor(diffMs / 60000);
    
    // Less than 10 seconds = just now
    if (diffSecs < 10) return "Just now";
    // Less than 60 seconds = X seconds ago
    if (diffSecs < 60) return `${diffSecs}s ago`;
    // Less than 60 minutes = X minutes ago
    if (diffMins < 60) return `${diffMins}m ago`;
    // Less than 24 hours = X hours ago
    if (diffMins < 1440) return `${Math.floor(diffMins / 60)}h ago`;
    
    // Otherwise show full date and time
    return date.toLocaleDateString() + " " + date.toLocaleTimeString([], { 
      hour: '2-digit', 
      minute: '2-digit' 
    });
  } catch (e) {
    return timeStr;
  }
}

// Append message with animation and sanitization
function appendMessage(role, content, timeStr) {
  const div = document.createElement("div");
  div.className = "msg " + role;
  
  // Sanitize content to prevent XSS
  const safe = (content || "").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  
  div.innerHTML = `
    <div class="body">${safe}</div> 
    <div class="meta">${role} · ${formatTime(timeStr)}</div>
  `;
  
  chatWindow.appendChild(div);
  
  // Smooth scroll to bottom
  requestAnimationFrame(() => {
    chatWindow.scrollTo({
      top: chatWindow.scrollHeight,
      behavior: 'smooth'
    });
  });
}

// Render entire conversation
function renderConversation(messages) {
  chatWindow.innerHTML = "";
  
  if (!messages || messages.length === 0) {
    chatWindow.innerHTML = '<div style="text-align: center; color: #64748b; padding: 20px; font-size: 14px;">No messages yet. Start a conversation!</div>';
    return;
  }
  
  messages.forEach((m) => appendMessage(m.role, m.content, m.event_time || ""));
}

// Show loading indicator in chat
function showLoadingIndicator() {
  const loader = document.createElement("div");
  loader.className = "msg assistant loading-indicator";
  loader.id = "loading-indicator";
  loader.innerHTML = `
    <div class="body">
      <span class="typing-dots">
        <span>.</span><span>.</span><span>.</span>
      </span>
    </div>
  `;
  chatWindow.appendChild(loader);
  chatWindow.scrollTop = chatWindow.scrollHeight;
}

// Remove loading indicator
function removeLoadingIndicator() {
  const loader = document.getElementById("loading-indicator");
  if (loader) loader.remove();
}

// Send message with improved UX
async function sendMessage() {
  const text = chatInput.value.trim();
  if (!text) return;
  
  // Disable input during send
  sendBtn.disabled = true;
  chatInput.disabled = true;
  const originalBtnText = sendBtn.textContent;
  sendBtn.textContent = "Sending...";
  
  // Display user message immediately
  appendMessage("user", text, new Date().toISOString());
  chatInput.value = "";
  
  // Show loading indicator for AI response
  showLoadingIndicator();
  
  try {
    const payload = {
      session_id: currentSessionId,
      message: text,
    };
    
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || res.statusText);
    }
    
    const data = await res.json();
    currentSessionId = data.session_id;
    
    // Remove loading and render full conversation
    removeLoadingIndicator();
    renderConversation(data.messages);
    
    // Refresh sessions list in background
    loadSessions();
    
  } catch (e) {
    console.error("Chat error:", e);
    removeLoadingIndicator();
    
    // Show error message in chat
    appendMessage("assistant", `⚠️ Error: ${e.message || "Network error occurred"}`, new Date().toISOString());
    
  } finally {
    // Re-enable input
    sendBtn.disabled = false;
    chatInput.disabled = false;
    sendBtn.textContent = originalBtnText;
    chatInput.focus();
  }
}

// Event listeners for sending messages
sendBtn.addEventListener("click", sendMessage);

chatInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});

// Load sessions with loading state
async function loadSessions() {
  const originalBtnText = refreshSessionsBtn.textContent;
  refreshSessionsBtn.disabled = true;
  refreshSessionsBtn.textContent = "Loading...";
  
  try {
    const res = await fetch("/api/sessions");
    if (!res.ok) throw new Error("Failed to load sessions");
    
    const data = await res.json();
    sessionsList.innerHTML = "";
    
    if (!data.sessions || data.sessions.length === 0) {
      sessionsList.innerHTML = '<li style="text-align: center; color: #64748b; padding: 12px;">No sessions yet</li>';
      return;
    }
    
    data.sessions.forEach((s) => {
      const li = document.createElement("li");
      li.dataset.sessionId = s.session_id;
      
      if (s.session_id === currentSessionId) {
        li.classList.add("active");
      }
      
      // Truncate session ID if too long
      const displayId = s.session_id.length > 30 
        ? s.session_id.substring(0, 27) + "..." 
        : s.session_id;
      
      li.innerHTML = `
        <div><strong>${displayId}</strong></div>
        <div class="meta">
          First: ${formatTime(s.first_event)}<br/>
          Last: ${formatTime(s.last_event)}<br/>
          Messages: ${s.message_count}
        </div>
      `;
      
      li.addEventListener("click", () => openSession(s.session_id));
      li.setAttribute("role", "button");
      li.setAttribute("tabindex", "0");
      
      // Keyboard accessibility
      li.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openSession(s.session_id);
        }
      });
      
      sessionsList.appendChild(li);
    });
    
  } catch (e) {
    console.error("Load sessions error:", e);
    sessionsList.innerHTML = '<li style="text-align: center; color: #ef4444; padding: 12px;">⚠️ Failed to load sessions</li>';
    
  } finally {
    refreshSessionsBtn.disabled = false;
    refreshSessionsBtn.textContent = originalBtnText;
  }
}

// Open specific session
async function openSession(sessionId) {
  try {
    // Visual feedback
    chatWindow.innerHTML = '<div style="text-align: center; color: #64748b; padding: 20px;">Loading session...</div>';
    
    const res = await fetch("/api/session/" + encodeURIComponent(sessionId));
    if (!res.ok) throw new Error("Failed to open session");
    
    const data = await res.json();
    currentSessionId = data.session_id;
    renderConversation(data.messages);
    
    // Update active session in list
    await loadSessions();
    
  } catch (e) {
    console.error("Open session error:", e);
    chatWindow.innerHTML = '<div style="text-align: center; color: #ef4444; padding: 20px;">⚠️ Failed to load session</div>';
  }
}

// Refresh button listener
refreshSessionsBtn.addEventListener("click", loadSessions);

// CSV Upload with improved UX
async function uploadCSV() {
  const fileInput = document.getElementById("csvFile");
  const file = fileInput.files[0];
  const statusEl = document.getElementById("uploadStatus");
  const uploadBtn = event.target; // Get the button that triggered this
  
  if (!file) {
    statusEl.style.color = "#ef4444";
    statusEl.innerText = "⚠️ Please choose a CSV file.";
    return;
  }
  
  // Validate file type
  if (!file.name.toLowerCase().endsWith(".csv")) {
    statusEl.style.color = "#ef4444";
    statusEl.innerText = "⚠️ Please select a valid CSV file.";
    return;
  }
  
  // Show loading state
  uploadBtn.disabled = true;
  const originalBtnText = uploadBtn.textContent;
  uploadBtn.textContent = "Uploading...";
  statusEl.style.color = "#3b82f6";
  statusEl.innerText = "📤 Uploading...";
  
  try {
    const formData = new FormData();
    formData.append("file", file);
    
    const res = await fetch("/api/upload", {
      method: "POST",
      body: formData
    });
    
    const data = await res.json();
    
    if (data.error) {
      statusEl.style.color = "#ef4444";
      statusEl.innerText = "❌ Error: " + data.error;
    } else {
      statusEl.style.color = "#22c55e";
      statusEl.innerText = "✅ Successfully uploaded " + data.rows + " rows";
      
      // Clear file input
      fileInput.value = "";
      
      // Refresh sessions after upload
      setTimeout(() => loadSessions(), 500);
    }
    
  } catch (e) {
    console.error("Upload error:", e);
    statusEl.style.color = "#ef4444";
    statusEl.innerText = "❌ Network error during upload";
    
  } finally {
    uploadBtn.disabled = false;
    uploadBtn.textContent = originalBtnText;
  }
}

// Initialize on page load
document.addEventListener("DOMContentLoaded", () => {
  loadSessions();
  chatInput.focus();
});

// Add CSS for typing indicator animation and delete button styling
const style = document.createElement('style');
style.textContent = `
  .loading-indicator .typing-dots {
    display: inline-flex;
    gap: 4px;
  }
  
  .loading-indicator .typing-dots span {
    animation: typingDot 1.4s infinite;
    opacity: 0.3;
  }
  
  .loading-indicator .typing-dots span:nth-child(2) {
    animation-delay: 0.2s;
  }
  
  .loading-indicator .typing-dots span:nth-child(3) {
    animation-delay: 0.4s;
  }
  
  @keyframes typingDot {
    0%, 60%, 100% {
      opacity: 0.3;
      transform: translateY(0);
    }
    30% {
      opacity: 1;
      transform: translateY(-8px);
    }
  }
  
  .delete-session-btn {
    padding: 4px 8px !important;
    font-size: 16px !important;
    min-width: auto !important;
    width: auto !important;
    height: auto !important;
    line-height: 1 !important;
    background: rgba(239, 68, 68, 0.2) !important;
    color: #ef4444 !important;
    border-radius: 6px !important;
    flex-shrink: 0;
  }
  
  .delete-session-btn:hover {
    background: rgba(239, 68, 68, 0.3) !important;
    transform: scale(1.1) !important;
  }
`;
document.head.appendChild(style);