export type User = {id:number; username:string; display_name:string; public_key:string|null; online?:boolean; last_seen?:string|null};
export type Me = User & {encrypted_private_key:string|null; show_presence:boolean};
export type Member = User & {role:"owner"|"admin"|"member"; joined_at:string; joined_after_id:number};
export type Chat = {id:number; kind:"direct"|"group"; name:string; role:Member["role"]; revision:number; member_count:number; unread:number; joined_after_id:number; last_message:Message|null; created_at:string; peer:User|null};
export type ChatDetail = Chat & {members:Member[]};
export type Message = {id:number; client_id:string|null; chat_id:number; sender_id:number|null; sender_name:string|null; sender_public_key:string|null; kind:"encrypted"|"system"|"legacy"; content:string; reply_to_id:number|null; revision:number; created_at:string; edited_at:string|null; deleted_at:string|null; reactions:{user_id:number;emoji:string}[]; receipts:{total:number;delivered:number;read:number}|null};
export type Page = {messages:Message[]; next_before:number|null};
// Older encrypted messages may still contain attachment metadata.
export type Payload = {chatId:number; clientId:string; senderId:number; text:string; file?:unknown};
