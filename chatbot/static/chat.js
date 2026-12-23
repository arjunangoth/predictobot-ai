"use strict";
const $ = id => document.getElementById(id);
const KEY = "predicto.chat.v1";
const SAVE_KEY = "predicto.chat.save";
const THEME_KEY = "predicto.chat.theme";
const id = () => crypto.randomUUID ? crypto.randomUUID() : Date.now() + "-" + Math.random();
const makeChat = () => ({id: id(), title: "New conversation", messages: []});
let storageOK = true;
function read(key) { try { return localStorage.getItem(key); } catch { storageOK = false; return null; } }
function write(key, value) { try { localStorage.setItem(key, value); } catch { storageOK = false; } }
function remove(key) { try { localStorage.removeItem(key); } catch { storageOK = false; } }
let saved = read(SAVE_KEY) !== "off";
let chats = [];
try {
  const candidate = JSON.parse(saved ? read(KEY) || "[]" : "[]");
  if (Array.isArray(candidate)) chats = candidate.filter(c =>
    c && typeof c.id === "string" && typeof c.title === "string" && Array.isArray(c.messages) &&
    c.messages.every(m => m && ["user","assistant"].includes(m.role) && typeof m.content === "string"))
    .map(c => ({...c, messages: c.messages.filter(m => m.content.trim())}));
} catch { chats = []; }
if (!chats.length) chats = [makeChat()];
let activeId = chats[0].id;
let controller = null;
let sending = false;
const current = () => chats.find(c => c.id === activeId);
function persist() {
  if (saved) write(KEY, JSON.stringify(chats.filter(c => c.messages.length)));
  else remove(KEY);
}
function status(message = "", error = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", error);
}
function closeMenu() { $("sidebar").classList.remove("open"); $("menu").setAttribute("aria-expanded","false"); }
function renderHistory() {
  $("history").replaceChildren();
  for (const c of chats) {
    const row = document.createElement("div");
    row.className = "history-row" + (c.id === activeId ? " active" : "");
    const title = document.createElement("button");
    title.className = "history-title"; title.textContent = c.title; title.disabled = sending;
    title.onclick = () => { activeId = c.id; closeMenu(); status(); render(); };
    const del = document.createElement("button");
    del.className = "history-remove"; del.textContent = "×"; del.disabled = sending;
    del.setAttribute("aria-label", "Delete " + c.title);
    del.onclick = () => {
      if (!confirm("Delete this conversation?")) return;
      chats = chats.filter(x => x.id !== c.id);
      if (!chats.length) chats.push(makeChat());
      if (activeId === c.id) activeId = chats[0].id;
      persist(); status(); render();
    };
    row.append(title, del); $("history").append(row);
  }
}
function messageElement(m) {
  const row = document.createElement("article");
  row.className = "message " + m.role;
  const head = document.createElement("div");
  head.className = "message-head"; head.textContent = m.role === "user" ? "You" : "Predicto";
  const bubble = document.createElement("div"); bubble.className = "bubble"; bubble.textContent = m.content || "Thinking…";
  row.append(head,bubble);
  if (m.role === "assistant" && m.content) {
    const copy = document.createElement("button");
    copy.className = "secondary copy"; copy.textContent = "Copy";
    copy.onclick = async () => {
      try { await navigator.clipboard.writeText(m.content); copy.textContent = "Copied"; }
      catch { status("Clipboard unavailable. Select the text to copy it.", true); }
    };
    row.append(copy);
  }
  return row;
}
function render() {
  const c = current();
  $("chat-title").textContent = c.title;
  $("messages").replaceChildren();
  if (!c.messages.length) {
    $("messages").append($("welcome").content.cloneNode(true));
    $("messages").querySelectorAll("[data-prompt]").forEach(b => {
      b.onclick = () => { $("prompt").value = b.dataset.prompt; $("prompt").focus(); };
    });
  } else {
    for (const m of c.messages) $("messages").append(messageElement(m));
    $("messages").scrollTop = $("messages").scrollHeight;
  }
  $("send").disabled = sending; $("prompt").disabled = sending;
  $("new").disabled = sending; $("clear").disabled = sending;
  $("style").disabled = sending; $("save").disabled = sending || !storageOK;
  $("export").disabled = sending || !c.messages.length;
  $("stop").hidden = !sending; $("retry").hidden = sending || !c.messages.some(m => m.role === "user");
  renderHistory();
}
function newChat() {
  if (sending) return;
  if (!current().messages.length) { closeMenu(); return; }
  const c = makeChat(); chats.unshift(c); activeId = c.id; status(); render(); closeMenu(); $("prompt").focus();
}
function historyForRequest(messages) {
  // Send the latest complete turns, dropping whole user/assistant pairs.
  const recent = messages.filter(m => m.content.trim()).map(m => ({role:m.role,content:m.content}));
  while (recent.length > 59 || recent.reduce((n,m) => n+m.content.length,0) > 48000) {
    if (recent.length <= 1) break;
    recent.splice(0,2);
  }
  return recent;
}
async function generate() {
  if (sending) return;
  const c = current();
  const last = c.messages[c.messages.length-1];
  if (!last || last.role !== "user") return;
  const messages = historyForRequest(c.messages);
  const answer = {role:"assistant",content:""};
  c.messages.push(answer);
  sending = true; controller = new AbortController();
  render(); status("Generating response…");
  const bubble = $("messages").lastElementChild.querySelector(".bubble");
  let completed = false;
  let reader;
  try {
    const response = await fetch("/api/chat",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({messages,style:$("style").value}),signal:controller.signal,
    });
    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      throw new Error(typeof errorData.detail === "string" ? errorData.detail : "Could not start a response.");
    }
    if (!response.body) throw new Error("Streaming is not available in this browser.");
    reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    const consume = line => {
      if (!line.trim()) return;
      const part = JSON.parse(line);
      if (part.type === "delta" && typeof part.text === "string") {
        answer.content += part.text;
        const nearBottom = $("messages").scrollHeight - $("messages").scrollTop - $("messages").clientHeight < 120;
        bubble.textContent = answer.content;
        if (nearBottom) $("messages").scrollTop = $("messages").scrollHeight;
      } else if (part.type === "error") throw new Error(part.message || "Model request failed.");
      else if (part.type === "done") completed = true;
    };
    while (true) {
      const {done,value} = await reader.read();
      if (done) break;
      pending += decoder.decode(value,{stream:true});
      const lines = pending.split("\n"); pending = lines.pop();
      lines.forEach(consume);
    }
    pending += decoder.decode();
    if (pending.trim()) consume(pending);
    if (!completed) throw new Error("Response interrupted. Try regenerating.");
    status("Response complete.");
  } catch (e) {
    status(e.name === "AbortError" ? "Response stopped." : e.message || "Request failed.", e.name !== "AbortError");
  } finally {
    if (reader) { try { await reader.cancel(); } catch {} }
    if (!answer.content.trim()) c.messages.pop();
    sending = false; controller = null; persist(); render();
    $("prompt").focus();
  }
}
$("compose").addEventListener("submit", async e => {
  e.preventDefault();
  const text = $("prompt").value.trim();
  if (!text || sending) return;
  const c = current();
  // If an earlier response failed, replace its unanswered user turn instead of sending invalid roles.
  if (c.messages.at(-1)?.role === "user") c.messages.pop();
  c.messages.push({role:"user",content:text});
  if (c.title === "New conversation") c.title = text.replace(/\s+/g," ").slice(0,50);
  $("prompt").value = ""; persist(); await generate();
});
$("retry").onclick = async () => {
  if (sending) return;
  const c = current();
  if (c.messages.at(-1)?.role === "assistant") c.messages.pop();
  persist(); await generate();
};
$("stop").onclick = () => controller?.abort();
$("prompt").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !sending) {
    e.preventDefault(); $("compose").requestSubmit();
  }
});
$("new").onclick = newChat;
$("clear").onclick = () => {
  if (sending || !confirm("Delete all conversation history on this device?")) return;
  chats = [makeChat()]; activeId = chats[0].id; remove(KEY); status("Conversation history cleared."); render();
};
$("save").checked = saved && storageOK;
$("save").onchange = () => {
  saved = $("save").checked;
  write(SAVE_KEY,saved ? "on" : "off");
  persist(); status(saved ? "History is saved on this device." : "History will only remain in this open tab.");
};
$("export").onclick = () => {
  const c = current();
  const blob = new Blob([JSON.stringify({title:c.title,messages:c.messages},null,2)],{type:"application/json"});
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a"); link.href=url; link.download="predicto-chat.json"; link.click();
  setTimeout(() => URL.revokeObjectURL(url),1000);
};
function theme(value) {
  document.documentElement.dataset.theme = value;
  $("theme").textContent = value === "dark" ? "☀" : "☾";
  $("theme").setAttribute("aria-label", value === "dark" ? "Switch to light theme" : "Switch to dark theme");
  write(THEME_KEY,value);
}
theme(read(THEME_KEY) === "light" ? "light" : "dark");
$("theme").onclick = () => theme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
$("menu").onclick = () => {
  const open = $("sidebar").classList.toggle("open");
  $("menu").setAttribute("aria-expanded",String(open));
};
$("messages").onclick = closeMenu;
document.addEventListener("keydown", e => { if (e.key === "Escape") closeMenu(); });
fetch("/api/config").then(r => { if (!r.ok) throw Error(); return r.json(); }).then(c => {
  $("model").textContent = c.model + (c.local ? " · Local endpoint" : " · Remote endpoint");
  $("provider-note").textContent = c.local ? "Model configured locally." : "Messages are sent to the configured remote provider.";
}).catch(() => { $("model").textContent = "Model configuration unavailable"; });
render();
