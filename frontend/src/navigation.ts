import type {Chat} from "./types";

export type InboxView = "chats" | "archive" | "contacts";
export const archiveKey = (userId: number) => "chat.archive." + userId;
export function readArchive(userId: number): number[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(archiveKey(userId)) || "[]");
    return Array.isArray(value) ? [...new Set(value.filter((id): id is number => Number.isSafeInteger(id) && id > 0))] : [];
  } catch { return []; }
}
export function writeArchive(userId: number, ids: number[]) {
  localStorage.setItem(archiveKey(userId), JSON.stringify(ids));
}
export function inboxChats(chats: Chat[], archived: number[], view: InboxView, search = "", filter = "all") {
  const q = search.trim().toLowerCase();
  return chats.filter(c =>
    (view === "contacts" ? c.kind === "direct" && !!c.peer : archived.includes(c.id) === (view === "archive")) &&
    (c.name.toLowerCase().includes(q) || c.peer?.username.toLowerCase().includes(q)) &&
    (view === "contacts" || filter === "all" || filter === "unread" && c.unread > 0 || filter === "groups" && c.kind === "group"));
}
export function unreadCount(chats: Chat[]) {
  return chats.reduce((total, c) => total + c.unread, 0);
}
export function dayParts(timestamp: string, now = new Date()) {
  const d = new Date(timestamp);
  return {
    number: String(d.getDate()).padStart(2, "0"),
    label: d.toLocaleDateString("en-GB", {day:"numeric",month:"long",year:"numeric"}),
    day: d.toDateString() === now.toDateString() ? "Today" : d.toLocaleDateString("en-GB",{weekday:"long"})
  };
}
