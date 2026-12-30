import {useState,useEffect,useRef,useCallback,FormEvent} from "react";
import {useQuery,useQueryClient,useInfiniteQuery} from "@tanstack/react-query";
import {ArrowDown,ArrowLeft,ArrowRight,Check,CheckCheck,Copy,Ellipsis,Lock,LogOut,Menu,Moon,Plus,Search,Shield,Smile,Sun,Trash2,Users,X} from "lucide-react";
import {archiveKey,readArchive,writeArchive,inboxChats,unreadCount,dayParts,type InboxView} from "./navigation";
import {api,ApiError,errorText,onUnauthorized} from "./api";
import {createKeys,unlockKey,PrivateKey,trustedKey,encryptPayload,decryptPayload,fingerprint} from "./crypto";
import {useRealtime,Event} from "./realtime";
import type {Me,User,Chat,ChatDetail,Member,Message,Payload,Page} from "./types";

function initials(name:string){return name.trim().split(/\s+/).slice(0,2).map(s=>s[0]?.toUpperCase()).join("")||"?"}
function time(t:string){return new Date(t).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",hourCycle:"h23"})}
function date(t:string){return new Date(t).toLocaleDateString([], {month:"short",day:"numeric",year:new Date(t).getFullYear()===new Date().getFullYear()?undefined:"numeric"})}
function Avatar({name,group=false,online=false}:{name:string;id?:number;group?:boolean;online?:boolean}){
  return <span className="avatar">{group?<Users size={19}/>:initials(name)}{online&&<i className="online-dot"/>}</span>
}
function IconButton({label,children,onClick,disabled=false}:{label:string;children:React.ReactNode;onClick:()=>void;disabled?:boolean}){
  return <button type="button" className="icon-btn" title={label} aria-label={label} onClick={onClick} disabled={disabled}>{children}</button>
}
function Modal({title,onClose,children}:{title:string;onClose:()=>void;children:React.ReactNode}){
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{const dialog=ref.current;dialog?.showModal();return()=>dialog?.close()},[]);
  return <dialog ref={ref} className="modal" aria-label={title} onCancel={e=>{e.preventDefault();onClose()}} onClick={e=>{if(e.target===ref.current)onClose()}}><section><header><h2>{title}</h2><IconButton label="Close" onClick={onClose}><X size={20}/></IconButton></header>{children}</section></dialog>
}
function ThemeButton({theme,onTheme}:{theme:string;onTheme:(value:string)=>void}){
  return <IconButton label={theme==="light"?"Switch to dark mode":"Switch to light mode"} onClick={()=>onTheme(theme==="light"?"dark":"light")}>{theme==="light"?<Moon size={18}/>:<Sun size={18}/>}</IconButton>
}
function AuthLayout({number,title,theme,onTheme,children}:{number:string;title:string;theme:string;onTheme:(value:string)=>void;children:React.ReactNode}){
  return <div className="auth-page">
    <header className="auth-header"><span><b>Chat Application</b> // {number} // {title}</span><ThemeButton theme={theme} onTheme={onTheme}/></header>
    <div className="auth-stage" data-section={number}><div className="auth-number" aria-hidden="true">{number}</div><div className="auth-side-label" aria-hidden="true">Authentication // {number}</div><main className="auth-panel">{children}</main></div>
  </div>
}
function Auth({onSuccess,theme,onTheme}:{onSuccess:(me:Me)=>void;theme:string;onTheme:(value:string)=>void}){
  const [register,setRegister]=useState(false),[username,setUsername]=useState(""),[name,setName]=useState(""),[password,setPassword]=useState(""),[error,setError]=useState(""),[busy,setBusy]=useState(false);
  async function submit(e:FormEvent){e.preventDefault();setError("");setBusy(true);try{const me=await api<Me>(register?"/auth/register":"/auth/login","POST",register?{username,display_name:name,password}:{username,password});onSuccess(me)}catch(e){setError(errorText(e))}finally{setBusy(false)}}
  return <AuthLayout number={register?"02":"00"} title={register?"Register":"Login"} theme={theme} onTheme={onTheme}>
    <h1>{register?"Create account":"Login"}</h1>
    <form onSubmit={submit} className="form">
      <label><span><span aria-hidden="true">01 // </span>Username</span><input aria-label="Username" placeholder="Username" autoComplete="username" required value={username} maxLength={32} onChange={e=>setUsername(e.target.value)}/></label>
      {register&&<label><span><span aria-hidden="true">02 // </span>Full Name</span><input aria-label="Full Name" placeholder="Full name" autoComplete="name" required maxLength={100} value={name} onChange={e=>setName(e.target.value)}/></label>}
      <label><span><span aria-hidden="true">{register?"03":"02"} // </span>Password</span><input aria-label="Password" placeholder="Password" type="password" autoComplete={register?"new-password":"current-password"} required minLength={register?10:1} maxLength={128} value={password} onChange={e=>setPassword(e.target.value)}/></label>
      {error&&<p role="alert" className="error">{error}</p>}
      <button className="primary" disabled={busy}>{busy?"Please wait…":register?"Register":"Login"} <ArrowRight aria-hidden="true" size={20}/></button>
    </form>
    <button className="text-button auth-toggle" onClick={()=>{setRegister(!register);setError("")}}>{register?"Already have an account? Login":"Need an account? Register"}</button>
  </AuthLayout>
}
function KeyGate({me,onUnlocked,onMe,onLogout,onSessionCheck,theme,onTheme}:{theme:string;onTheme:(value:string)=>void;me:Me;onUnlocked:(key:PrivateKey)=>void;onMe:(me:Me)=>void;onLogout:()=>void;onSessionCheck:()=>Promise<Me|null|undefined>}){
  const [pass,setPass]=useState(""),[confirm,setConfirm]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const first=!me.public_key;
  async function submit(e:FormEvent){
    e.preventDefault();setBusy(true);setError("");
    try{
      if(first){
        if(pass.length<12 || pass!==confirm)throw new Error("Use at least 12 characters and confirm the same passphrase.");
        const keys=await createKeys(me.username,pass);
        const key=await unlockKey(keys.encrypted_private_key,pass,keys.public_key);
        const updated=await api<Me>("/me/keys","PUT",{...keys,account_id:me.id});
        onMe(updated);
        onUnlocked(key);
      }else{
        onUnlocked(await unlockKey(me.encrypted_private_key!,pass,me.public_key!));
      }
    }catch(error){
      if(first&&error instanceof ApiError&&error.status===409){
        setPass("");
        setConfirm("");
        const current=await onSessionCheck();
        if(current===undefined||current?.id===me.id&&!current.public_key)setError(errorText(error));
      }else{
        setError(errorText(error));
      }
    }finally{setBusy(false)}
  }
  return <AuthLayout number="00" title="Encryption" theme={theme} onTheme={onTheme}><h1>{first?"Set up encryption":"Unlock your messages"}</h1><p className="muted">Signed in as <b>@{me.username}</b></p><p className="muted">{first?"Choose a separate encryption passphrase. It protects your private key and is never sent to the server. Keep it safe: we cannot recover it for you.":"Your private key is encrypted. Unlock it locally to read or send messages."}</p><form className="form" onSubmit={submit}><label>Encryption passphrase<input type="password" autoComplete={first?"new-password":"current-password"} required value={pass} onChange={e=>setPass(e.target.value)}/></label>{first&&<label>Confirm passphrase<input type="password" autoComplete="new-password" value={confirm} required onChange={e=>setConfirm(e.target.value)}/></label>}{error&&<p role="alert" className="error">{error}</p>}<button className="primary" disabled={busy}>{busy?"Working locally…":first?"Create encryption keys":"Unlock messages"}</button></form><button className="text-button" disabled={busy} onClick={onLogout}>Switch account</button></AuthLayout>
}
function useDecoded(message:Message|null,key:PrivateKey,uid:number){
  const [decoded,setDecoded]=useState<{payload:Payload|null;error:string;loading:boolean}>({payload:null,error:"",loading:!!message});
  useEffect(()=>{
    let cancelled=false;
    setDecoded({payload:null,error:"",loading:!!message&&!message.deleted_at&&message.kind==="encrypted"});
    if(message&&!message.deleted_at&&message.kind==="encrypted")decryptPayload(message,key,uid).then(payload=>{if(!cancelled)setDecoded({payload,error:"",loading:false})}).catch(e=>{if(!cancelled)setDecoded({payload:null,error:errorText(e),loading:false})});
    return()=>{cancelled=true};
  },[message?.id,message?.content,message?.sender_public_key,message?.deleted_at,key,uid]);
  return decoded;
}
function Preview({message,privateKey,uid}:{message:Message|null;privateKey:PrivateKey;uid:number}){
  const {payload,error,loading}=useDecoded(message,privateKey,uid);
  if(!message)return <span className="muted">No messages yet</span>;
  if(message.deleted_at)return <span className="muted">Message deleted</span>;
  if(message.kind==="system"||message.kind==="legacy")return <>{message.content}</>;
  return <>{loading?"Encrypted message":error?"Unable to decrypt":payload?.text||"Message"}</>
}
function PersonSearch({excluded,onChoose}:{excluded:number[];onChoose:(u:User)=>void}){
  const [q,setQ]=useState("");
  const query=useQuery({queryKey:["users",q],queryFn:()=>api<User[]>("/users?q="+encodeURIComponent(q)),enabled:q.trim().length>=2});
  const users=query.data?.filter(u=>!excluded.includes(u.id))||[];
  return <div><div className="search"><Search size={17}/><input aria-label="Search users" placeholder="Username or name" value={q} onChange={e=>setQ(e.target.value)}/></div>{query.isFetching&&<p className="muted small">Searching…</p>}{query.isError&&<p className="error">{errorText(query.error)}</p>}{q.length>=2&&!query.isFetching&&users.length===0&&<p className="muted small">No matching users.</p>}<div className="person-results">{users.map(u=><button type="button" key={u.id} disabled={!u.public_key} className="person" onClick={()=>{onChoose(u);setQ("")}}><Avatar id={u.id} name={u.display_name}/><span><b>{u.display_name}</b><small>@{u.username}{!u.public_key?" · Encryption not set up":""}</small></span><Plus size={17}/></button>)}</div></div>
}
function NewChat({kind,onClose,onCreated}:{kind:"direct"|"group";onClose:()=>void;onCreated:(id:number)=>void}){
  const [selected,setSelected]=useState<User[]>([]),[name,setName]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState("");
  async function create(e:FormEvent){e.preventDefault();setBusy(true);setError("");try{const result=await api<ChatDetail>("/chats","POST",{kind,name:kind==="group"?name:null,member_ids:selected.map(u=>u.id)});onCreated(result.id)}catch(e){setError(errorText(e))}finally{setBusy(false)}}
  return <Modal title={kind==="group"?"Create New Group":"Start New Chat"} onClose={onClose}>
    <form className="form" onSubmit={create}>
      {kind==="group"&&<label>Group name<input value={name} maxLength={100} required placeholder="Enter Group Name" onChange={e=>setName(e.target.value)}/></label>}
      <label>{kind==="direct"?"Find a person":"Add members"}</label>
      <PersonSearch excluded={selected.map(u=>u.id)} onChoose={u=>setSelected(s=>kind==="direct"?[u]:[...s,u])}/>
      <div className="chips">{selected.map(u=><button type="button" className="chip" key={u.id} onClick={()=>setSelected(s=>s.filter(x=>x.id!==u.id))}>{u.display_name}<X size={13}/></button>)}</div>
      {error&&<p role="alert" className="error">{error}</p>}
      <div className="dialog-buttons"><button className={kind==="group"?"group-primary":"chat-primary"} disabled={busy||(kind==="direct"&&selected.length!==1)||(kind==="group"&&!name.trim())}>{busy?"Creating…":kind==="group"?"Create Group":"Start Chat"}</button>
      <button type="button" className="cancel-btn" onClick={onClose}>Cancel</button></div>
    </form></Modal>
}
function Identity({user}:{user:User}){
  const [value,setValue]=useState("");
  useEffect(()=>{let active=true;if(user.public_key)fingerprint(user.public_key).then(f=>{if(active)setValue(f)}).catch(()=>setValue("Invalid key"));else setValue("Not set up");return()=>{active=false}},[user.public_key]);
  return <div className="identity"><b>{user.display_name}</b><code>{value}</code><button className="text-button" onClick={()=>navigator.clipboard.writeText(value)}><Copy size={14}/> Copy fingerprint</button></div>
}
function ChatInfo({chat,me,onClose,onChanged,onRemoved,focusSection}:{chat:ChatDetail;me:Me;onClose:()=>void;onChanged:()=>void;onRemoved:()=>void;focusSection?:"add"|"leave"}){
  const [name,setName]=useState(chat.name),[error,setError]=useState(""),[busy,setBusy]=useState(false),[identity,setIdentity]=useState<Member|null>(null);
  const admin=chat.role==="owner"||chat.role==="admin";
  const addSection=useRef<HTMLDivElement>(null),leaveButton=useRef<HTMLButtonElement>(null);
  useEffect(()=>{
    if(!focusSection)return;
    const frame=requestAnimationFrame(()=>{
      if(focusSection==="add")addSection.current?.querySelector("input")?.focus();
      else leaveButton.current?.focus();
    });
    return()=>cancelAnimationFrame(frame);
  },[focusSection]);
  async function action(path:string,method:string,body?:unknown,exit=false){
    setBusy(true);setError("");
    try{await api("/chats/"+chat.id+path,method,body);if(exit)onRemoved();else onChanged()}catch(e){setError(errorText(e))}finally{setBusy(false)}
  }
  return <Modal title={chat.kind==="group"?"Group details":"Contact details"} onClose={onClose}><div className="info-heading"><Avatar id={chat.id} name={chat.name} group={chat.kind==="group"}/><div><h3>{chat.name}</h3><span className="muted">{chat.kind==="group"?chat.member_count+" members":chat.peer?.username}</span></div></div>
    {chat.kind==="group"&&admin&&<form className="inline-form" onSubmit={e=>{e.preventDefault();action("","PATCH",{name})}}><input aria-label="Group name" value={name} onChange={e=>setName(e.target.value)} maxLength={100}/><button className="secondary" disabled={busy||!name.trim()||name===chat.name}>Rename</button></form>}
    {chat.kind==="group"&&<p className="note"><Lock size={16}/> New members see messages from their join date. Removed members lose access immediately, but may keep downloaded copies.</p>}
    <div className="section-label">Members</div><div className="member-list">{chat.members.map(m=><div className="member-row" key={m.id}><button className="person" onClick={()=>setIdentity(identity?.id===m.id?null:m)}><Avatar id={m.id} online={m.online} name={m.display_name}/><span><b>{m.display_name}{m.id===me.id?" (you)":""}</b><small>{chat.kind==="group"?m.role:"@"+m.username}</small></span><Shield size={15}/></button>{chat.kind==="group"&&m.id!==me.id&&admin&&(chat.role==="owner"||m.role==="member")&&<div className="member-actions">{chat.role==="owner"&&<select aria-label={"Role for "+m.display_name} value={m.role} disabled={busy} onChange={e=>action("/members/"+m.id,"PATCH",{role:e.target.value})}><option value="member">Member</option><option value="admin">Admin</option></select>}{m.role!=="owner"&&<IconButton label={"Remove "+m.display_name} disabled={busy} onClick={()=>{if(window.confirm("Remove "+m.display_name+" from the group?"))action("/members/"+m.id,"DELETE")}}><X size={17}/></IconButton>}{chat.role==="owner"&&<button className="text-button small" disabled={busy} onClick={()=>{if(window.confirm("Transfer ownership to "+m.display_name+"? You will become an admin."))action("/owner","POST",{user_id:m.id})}}>Make owner</button>}</div>}</div>)}</div>
    {identity&&<Identity user={identity}/>}
    {chat.kind==="group"&&admin&&<div className="add-section" ref={addSection}><div className="section-label">Add member</div><PersonSearch excluded={chat.members.map(m=>m.id)} onChoose={u=>{if(window.confirm("Add "+u.display_name+"? They will only see new messages."))action("/members","POST",{user_id:u.id})}}/></div>}
    {error&&<p role="alert" className="error">{error}</p>}
    {chat.kind==="group"&&<div className="danger-zone">{chat.role==="owner"?<><p className="muted small">Transfer ownership before leaving, or delete this group for everyone.</p><button className="danger" disabled={busy} onClick={()=>{if(window.confirm("Delete this group for all members? This cannot be undone from the app."))action("","DELETE",undefined,true)}}><Trash2 size={16}/> Delete group</button></>:<button className="danger" ref={leaveButton} disabled={busy} onClick={()=>{if(window.confirm("Leave this group and lose access to its message history?"))action("/members/"+me.id,"DELETE",undefined,true)}}><LogOut size={16}/> Leave group</button>}</div>}
  </Modal>
}
const reactions=["👍","❤️","😂","😮","😢","🎉"];
function MessageBubble({message,me,privateKey,onReply,onEdit,onDelete,onReact,chatRevision,reply}:{message:Message;me:Me;privateKey:PrivateKey;onReply:()=>void;onEdit:(payload:Payload)=>void;onDelete:()=>void;onReact:(emoji:string,active:boolean)=>void;chatRevision:number;reply?:Message}){
  const {payload,error,loading}=useDecoded(message,privateKey,me.id);
  const [menu,setMenu]=useState(false);
  const mine=message.sender_id===me.id;
  if(message.kind==="system")return <div className="system-msg">{message.content} <span>{time(message.created_at)}</span></div>;
  const counts=reactions.map(emoji=>({emoji,count:message.reactions.filter(r=>r.emoji===emoji).length,active:message.reactions.some(r=>r.emoji===emoji&&r.user_id===me.id)})).filter(r=>r.count);
  return <div className={"message-row "+(mine?"mine":"")}><div className="bubble-wrap"><div className={"bubble "+(mine?"own":"")}><div className="message-meta"><span className="sender-name">{mine?"You":message.sender_name||"Unknown sender"}</span><span aria-hidden="true">·</span><div className="message-time">{message.edited_at&&"edited · "}{time(message.created_at)}{mine&&message.receipts&&(message.receipts.read===message.receipts.total&&message.receipts.total>0?<span className="read" title="Read by all recipients"><CheckCheck size={15}/> Read</span>:message.receipts.delivered>0?<span title={message.receipts.delivered+" delivered; "+message.receipts.read+" read"}><CheckCheck size={15}/></span>:<Check size={15}/>)}</div></div>
    {message.reply_to_id&&<div className="quote"><b>{reply?.sender_name||"Reply"}</b><span>{reply?<Preview message={reply} privateKey={privateKey} uid={me.id}/>:"Earlier message"}</span></div>}
    {message.deleted_at?<i className="muted">Message deleted</i>:message.kind==="legacy"?<><span className="legacy-tag">Imported · unencrypted</span><p>{message.content}</p></>:loading?<span className="muted">Decrypting…</span>:error?<span className="decrypt-error" title={error}><Lock size={14}/> Unable to decrypt</span>:<>{payload?.text?<p>{payload.text}</p>:payload?.file&&<i className="muted">Attachment unavailable</i>}</>}

    </div>{counts.length>0&&<div className="reaction-counts">{counts.map(r=><button className={r.active?"active":""} key={r.emoji} aria-pressed={r.active} title={r.active?"Remove your reaction":"React with "+r.emoji} onClick={()=>onReact(r.emoji,!r.active)}>{r.emoji} {r.count}</button>)}</div>}</div>
    {!message.deleted_at&&<div className="bubble-actions"><IconButton label="Message actions" onClick={()=>setMenu(!menu)}><Ellipsis size={18}/></IconButton>{menu&&<div className="message-menu"><div className="emoji-list">{reactions.map(emoji=><button key={emoji} onClick={()=>{onReact(emoji,true);setMenu(false)}}>{emoji}</button>)}</div><button onClick={()=>{onReply();setMenu(false)}}>Reply</button>{mine&&payload&&message.revision===chatRevision&&<button onClick={()=>{onEdit(payload);setMenu(false)}}>Edit</button>}{mine&&<button className="danger-text" onClick={()=>{onDelete();setMenu(false)}}>Delete</button>}</div>}</div>}
  </div>
}
function SettingsPanel({me,theme,onTheme,onClose,onMe,onLock,onLogout}:{me:Me;theme:string;onTheme:(value:string)=>void;onClose:()=>void;onMe:(me:Me)=>void;onLock:()=>void;onLogout:()=>void}){
  const [name,setName]=useState(me.display_name),[presence,setPresence]=useState(me.show_presence),[error,setError]=useState(""),[status,setStatus]=useState(""),[busy,setBusy]=useState(false),[deletePassword,setDeletePassword]=useState("");
  async function save(e:FormEvent){e.preventDefault();setBusy(true);setError("");try{onMe(await api<Me>("/me","PATCH",{display_name:name,show_presence:presence}));setStatus("Saved.")}catch(e){setError(errorText(e))}finally{setBusy(false)}}
  async function deleteAccount(e:FormEvent){e.preventDefault();if(!window.confirm("Delete your account? You will lose your keys and group access. Recipients retain previously received messages."))return;setBusy(true);setError("");try{await api("/me","DELETE",{password:deletePassword});onLogout()}catch(e){setError(errorText(e))}finally{setBusy(false)}}
  async function enablePush(){
    setBusy(true);setError("");setStatus("");
    try{
      if(!("Notification" in window)||!("serviceWorker" in navigator)||!("PushManager" in window))throw new Error("Push notifications are not supported here. On iOS, install the app on your Home Screen.");
      const config=await api<{public_key:string|null}>("/push/config");
      if(!config.public_key)throw new Error("This server has not configured VAPID push keys.");
      if(await Notification.requestPermission()!=="granted")throw new Error("Notifications were not allowed.");
      const registration=await navigator.serviceWorker.getRegistration();
      if(!registration)throw new Error("Service worker is not ready. Use the production app.");
      const key=config.public_key.replace(/-/g,"+").replace(/_/g,"/");
      const bytes=Uint8Array.from(atob(key+"=".repeat((4-key.length%4)%4)),c=>c.charCodeAt(0));
      const sub=await registration.pushManager.getSubscription()||await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:bytes});
      await api("/push/subscribe","POST",sub.toJSON());setStatus("Push notifications enabled.");
    }catch(e){setError(errorText(e))}finally{setBusy(false)}
  }
  async function disablePush(){
    setBusy(true);setError("");try{const registration=await navigator.serviceWorker.getRegistration();const sub=await registration?.pushManager.getSubscription();if(sub){await api("/push/subscribe","DELETE",sub.toJSON());await sub.unsubscribe()}setStatus("Push notifications disabled.")}catch(e){setError(errorText(e))}finally{setBusy(false)}
  }
  return <Modal title="Settings" onClose={onClose}><div className="info-heading"><Avatar id={me.id} name={me.display_name}/><div><h3>{me.display_name}</h3><span className="muted">@{me.username}</span></div></div><form className="form" onSubmit={save}><label>Display name<input value={name} onChange={e=>setName(e.target.value)} required maxLength={100}/></label><label className="toggle"><input type="checkbox" checked={presence} onChange={e=>setPresence(e.target.checked)}/> Share online status and last seen</label><button className="secondary" disabled={busy}>Save profile</button></form>
    <div className="section-label">Appearance</div><div className="segmented"><button className={theme==="dark"?"selected":""} onClick={()=>onTheme("dark")}><Moon size={16}/> Dark</button><button className={theme==="light"?"selected":""} onClick={()=>onTheme("light")}><Sun size={16}/> Light</button></div>
    <div className="section-label">Notifications</div><p className="muted small">Push notifications never contain message content.</p><div className="inline-form"><button className="secondary" disabled={busy} onClick={enablePush}>Enable push</button><button className="secondary" disabled={busy} onClick={disablePush}>Disable</button></div>
    <div className="section-label">Encryption identity</div><Identity user={me}/><p className="muted small">Compare fingerprints with your contacts out of band. Your encryption passphrase is required on every device. Keep a safe copy; there is no recovery.</p>
    {error&&<p className="error">{error}</p>}{status&&<p className="success">{status}</p>}<div className="inline-form"><button className="secondary" onClick={onLock}><Lock size={16}/> Lock messages</button><button className="danger" onClick={onLogout}><LogOut size={16}/> Sign out</button></div><details className="danger-zone"><summary className="danger-text">Delete account</summary><p className="muted small">Transfer ownership or delete your groups first. This cannot be undone.</p><form className="form" onSubmit={deleteAccount}><label>Confirm login password<input type="password" autoComplete="current-password" value={deletePassword} required onChange={e=>setDeletePassword(e.target.value)}/></label><button className="danger" disabled={busy||!deletePassword}>Delete my account</button></form></details></Modal>
}
function DateDivider({timestamp}:{timestamp:string}){
  const day=dayParts(timestamp);
  return <div className="date-divider"><span className="date-number" aria-hidden="true">{day.number}.</span><time dateTime={timestamp}>{day.label} <span className="date-day">— {day.day}</span></time><span className="date-rule" aria-hidden="true"/></div>
}
function ChatWindow({chat,me,privateKey,typingUsers,onTyping,onBack,onInfo,onRefresh,onArchive,archived}:{chat:ChatDetail;me:Me;privateKey:PrivateKey;typingUsers:number[];onTyping:()=>void;onBack:()=>void;onInfo:(section?:"add"|"leave")=>void;onRefresh:()=>void;onArchive:()=>void;archived:boolean}){
  const qc=useQueryClient();
  const [draft,setDraft]=useState(""),[reply,setReply]=useState<Message|null>(null),[edit,setEdit]=useState<Message|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(""),[atBottom,setAtBottom]=useState(true),[emojiOpen,setEmojiOpen]=useState(false);
  const scrollRef=useRef<HTMLDivElement>(null),inputRef=useRef<HTMLTextAreaElement>(null),lastReceipt=useRef(""),lastTyping=useRef(0),sendId=useRef<string|null>(null);
  const history=useInfiniteQuery({queryKey:["messages",chat.id],queryFn:({pageParam})=>api<Page>("/chats/"+chat.id+"/messages"+(pageParam?"?before="+pageParam:"")),initialPageParam:null as number|null,getNextPageParam:last=>last.next_before??undefined});
  const messages=(history.data?.pages||[]).slice().reverse().flatMap(p=>p.messages);
  const newest=messages.at(-1)?.id;
  useEffect(()=>{
    if(atBottom&&scrollRef.current)scrollRef.current.scrollTop=scrollRef.current.scrollHeight;
  },[newest,atBottom]);
  useEffect(()=>{
    if(!newest||!atBottom||!document.hasFocus())return;
    const id=chat.id+":"+newest;
    if(lastReceipt.current===id)return;
    lastReceipt.current=id;
    api("/chats/"+chat.id+"/receipt","PUT",{message_id:newest,read:true}).catch(()=>{lastReceipt.current=""});
  },[newest,atBottom,chat.id]);
  useEffect(()=>{
    function focus(){if(newest&&atBottom){api("/chats/"+chat.id+"/receipt","PUT",{message_id:newest,read:true}).catch(()=>{})}}
    window.addEventListener("focus",focus);return()=>window.removeEventListener("focus",focus)
  },[newest,atBottom,chat.id]);
  useEffect(()=>{
    if(newest)api("/chats/"+chat.id+"/receipt","PUT",{message_id:newest,read:false}).catch(()=>{});
  },[newest,chat.id]);
  async function older(){
    const node=scrollRef.current,oldHeight=node?.scrollHeight||0,oldTop=node?.scrollTop||0;
    setAtBottom(false);
    await history.fetchNextPage();
    requestAnimationFrame(()=>{if(node)node.scrollTop=node.scrollHeight-oldHeight+oldTop});
  }
  function changeDraft(value:string){setDraft(value);sendId.current=null;if(Date.now()-lastTyping.current>1200){lastTyping.current=Date.now();onTyping()}}
  async function send(){
    if(busy||!draft.trim())return;
    setBusy(true);setError("");
    try{
      const latest=await api<ChatDetail>("/chats/"+chat.id);
      if(latest.revision!==chat.revision){onRefresh();throw new Error("Membership changed. Review the current members and send again.")}
      const recipients=await Promise.all(latest.members.map(u=>trustedKey(me.id,u)));
      const clientId=edit?.client_id||sendId.current||crypto.randomUUID();
      sendId.current=clientId;
      const payload:Payload={chatId:chat.id,clientId,senderId:me.id,text:draft.trim()};
      const ciphertext=await encryptPayload(payload,recipients,privateKey);
      if(edit)await api("/chats/"+chat.id+"/messages/"+edit.id,"PATCH",{revision:latest.revision,ciphertext});
      else await api("/chats/"+chat.id+"/messages","POST",{client_id:clientId,revision:latest.revision,ciphertext,reply_to_id:reply?.id});
      setDraft("");setReply(null);setEdit(null);sendId.current=null;setAtBottom(true);onRefresh();inputRef.current?.focus();
    }catch(e){setError(errorText(e));if(e instanceof ApiError&&e.status===409)onRefresh()}finally{setBusy(false)}
  }
  async function messageAction(path:string,method:string,body?:unknown){
    setError("");try{await api("/chats/"+chat.id+"/messages/"+path,method,body);qc.invalidateQueries({queryKey:["messages",chat.id]});qc.invalidateQueries({queryKey:["chats"]})}catch(e){setError(errorText(e))}
  }
  const names=typingUsers.map(id=>chat.members.find(m=>m.id===id)?.display_name).filter(Boolean);
  return <section className="chat-pane">
    <header className="chat-header">
      <div className="chat-back"><IconButton label="Back to chats" onClick={onBack}><ArrowLeft size={22}/></IconButton></div>
      <button className="chat-heading" onClick={()=>onInfo()}>
        <span><span className="chat-title"><b>{chat.name}</b>{chat.kind==="group"&&<span className="member-count" aria-label={chat.member_count+" members"}> ({String(chat.member_count).padStart(2,"0")})</span>}</span><small title={chat.kind==="group"?chat.members.map(m=>m.display_name).join(", "):undefined}>{names.length?names.join(", ")+" typing…":chat.kind==="group"?chat.members.map(m=>m.display_name).join(", "):chat.peer?.online?"Online":chat.peer?.last_seen?"Last seen "+date(chat.peer.last_seen)+" · "+time(chat.peer.last_seen):"Private conversation"}</small></span>
      </button>
      <div className="chat-header-actions"><button className="archive-action" onClick={onArchive}>{archived?"Unarchive":"Archive"}</button>
        {chat.kind==="group"&&chat.role!=="owner"&&<button className="leave-group" onClick={()=>onInfo("leave")}>Leave Group</button>}
        {chat.kind==="group"&&(chat.role==="owner"||chat.role==="admin")&&<button className="add-member" onClick={()=>onInfo("add")}>Add Member</button>}
        <IconButton label="Chat details" onClick={()=>onInfo()}><Ellipsis size={22}/></IconButton>
      </div>
    </header>
    <div className="message-scroll" ref={scrollRef} onScroll={e=>{const el=e.currentTarget;setAtBottom(el.scrollHeight-el.scrollTop-el.clientHeight<60)}}>
      <div className="message-inner">
        <div className="history-top">{history.hasNextPage&&<button className="text-button" onClick={older} disabled={history.isFetchingNextPage}>{history.isFetchingNextPage?"Loading…":"Load older messages"}</button>}<span className="note encryption-note"><Lock size={14}/> Messages are encrypted on your device. Verify contact fingerprints for identity assurance.</span>{chat.kind==="group"&&<span className="muted small">Your visible history starts when you joined.</span>}</div>
        {history.isLoading&&<p className="muted center">Loading messages…</p>}{history.isError&&<p className="error center">{errorText(history.error)} <button className="text-button" onClick={()=>history.refetch()}>Retry</button></p>}
        {!history.isLoading&&!messages.length&&<p className="muted empty-chat">No messages yet</p>}
        {messages.map((m,i)=><div key={m.id}>{(i===0||date(messages[i-1].created_at)!==date(m.created_at))&&<DateDivider timestamp={m.created_at}/>}<MessageBubble message={m} me={me} privateKey={privateKey} reply={messages.find(x=>x.id===m.reply_to_id)} chatRevision={chat.revision} onReply={()=>{setReply(m);setEdit(null);inputRef.current?.focus()}} onEdit={p=>{setEdit(m);setReply(null);setDraft(p.text);inputRef.current?.focus()}} onDelete={()=>{if(window.confirm("Delete this message for everyone?"))messageAction(String(m.id),"DELETE")}} onReact={(emoji,active)=>messageAction(m.id+"/reaction","PUT",{emoji,active})}/></div>)}
        {names.length>0&&<div className="typing-indicator"><i/><i/><i/><span>{names.join(", ")} typing</span></div>}
      </div>
    </div>
    {!atBottom&&<button className="jump-bottom" onClick={()=>setAtBottom(true)}><ArrowDown size={18}/></button>}
    <div className="composer-wrap">{error&&<div className="composer-error" role="alert">{error}<IconButton label="Dismiss error" onClick={()=>setError("")}><X size={15}/></IconButton></div>}
      {reply&&<div className="composer-context"><div><b>Replying to {reply.sender_name}</b><small><Preview message={reply} privateKey={privateKey} uid={me.id}/></small></div><IconButton label="Cancel reply" onClick={()=>setReply(null)}><X size={17}/></IconButton></div>}
      {edit&&<div className="composer-context"><div><b>Editing message</b><small>Membership changes prevent editing older messages.</small></div><IconButton label="Cancel edit" onClick={()=>{setEdit(null);setDraft("")}}><X size={17}/></IconButton></div>}
      <form className="composer" onSubmit={e=>{e.preventDefault();send()}}>
        <div className="emoji-container"><IconButton label="Insert emoji" onClick={()=>setEmojiOpen(!emojiOpen)}><Smile size={21}/></IconButton>{emojiOpen&&<div className="emoji-picker">{["😀","😂","❤️","👍","🎉","👋","🤔","🙌","😢","😎","🔥","🙏"].map(e=><button type="button" key={e} onClick={()=>{changeDraft(draft+e);setEmojiOpen(false);inputRef.current?.focus()}}>{e}</button>)}</div>}</div>
        <textarea ref={inputRef} aria-label="Message" value={draft} maxLength={20000} rows={1} placeholder="Type your message..." disabled={busy} onChange={e=>changeDraft(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send()}}}/>
        <button className="send-btn" aria-label={edit?"Save edit":"Send message"} disabled={busy||!draft.trim()}>{busy?<span className="spinner"/>:edit?<><Check size={16}/> Save</>:<>Send <ArrowRight aria-hidden="true" size={18}/></>}</button>
      </form><div className="composer-hint">Enter to send · Shift + Enter for a new line</div>
    </div>
  </section>
}
function Messenger({me,privateKey,theme,onTheme,onMe,onLock,onLogout}:{me:Me;privateKey:PrivateKey;theme:string;onTheme:(value:string)=>void;onMe:(me:Me)=>void;onLock:()=>void;onLogout:()=>void}){
  const qc=useQueryClient();
  const [selected,setSelected]=useState<number|null>(null),[search,setSearch]=useState(""),[filter,setFilter]=useState("all"),[modal,setModal]=useState<"direct"|"group"|"settings"|"info"|"add"|"leave"|null>(null),[showMenu,setShowMenu]=useState(false),[typing,setTyping]=useState<Record<number,Record<number,number>>>({}),[now,setNow]=useState(Date.now()),[view,setView]=useState<InboxView>("chats"),[archived,setArchived]=useState(()=>readArchive(me.id)),[archiveError,setArchiveError]=useState("");
  const chats=useQuery({queryKey:["chats"],queryFn:()=>api<Chat[]>("/chats"),refetchInterval:30000});
  const detail=useQuery({queryKey:["chat",selected],queryFn:()=>api<ChatDetail>("/chats/"+selected),enabled:selected!==null,refetchInterval:30000});
  const refresh=(id:number|null=selected)=>{qc.invalidateQueries({queryKey:["chats"]});if(id!==null){qc.invalidateQueries({queryKey:["chat",id]});qc.invalidateQueries({queryKey:["messages",id]})}};
  const remove=(id:number)=>{qc.removeQueries({queryKey:["chat",id]});qc.removeQueries({queryKey:["messages",id]});qc.setQueryData<Chat[]>(["chats"],old=>old?.filter(c=>c.id!==id));if(selected===id){setSelected(null);setModal(null)}qc.invalidateQueries({queryKey:["chats"]})};
  function onEvent(event:Event){
    const id=event.chat_id;
    if(event.type==="typing"&&id&&event.user_id){setTyping(old=>({...old,[id]:{...old[id],[event.user_id!]:Date.now()+3500}}));return}
    if(event.type==="chat_removed"&&id){remove(id);return}
    if(event.type==="presence"||event.type==="profile"){qc.invalidateQueries({queryKey:["chats"]});qc.invalidateQueries({queryKey:["chat"]});return}
    if(id&&(event.type==="messages"||event.type==="chat_changed"||event.type==="receipt")){qc.invalidateQueries({queryKey:["chats"]});qc.invalidateQueries({queryKey:["messages",id]});if(event.type==="chat_changed")qc.invalidateQueries({queryKey:["chat",id]});
      if(event.new_message&&event.sender_id!==me.id&&(!document.hasFocus()||selected!==id)&&typeof Notification!=="undefined"&&Notification.permission==="granted"){navigator.serviceWorker?.getRegistration().then(reg=>reg?.showNotification("Messages",{body:"You have a new message.",tag:"chat-"+id})).catch(()=>{})}
    }
  }
  const realtime=useRealtime(true,onEvent,()=>refresh());
  useEffect(()=>{const timer=window.setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer)},[]);
  useEffect(()=>{if(detail.error instanceof ApiError&&detail.error.status===404&&selected!==null)remove(selected)},[detail.error,selected]);
  const allChats=chats.data||[];
  const inbox=inboxChats(allChats,archived,"chats");
  const contacts=inboxChats(allChats,archived,"contacts");
  const unread=unreadCount(inbox);
  const filtered=inboxChats(allChats,archived,view,search,filter);
  const sectionNumber=view==="archive"?"02":view==="contacts"?"03":"01";
  const sectionTitle=view==="archive"?"Archive":view==="contacts"?"Contacts":"Chats";
  function navigate(next:InboxView){setView(next);setSelected(null);setModal(null);setSearch("");setFilter("all");setArchiveError("")}
  function select(id:number){setSelected(id);setModal(null);setArchiveError("")}
  function toggleArchive(id:number){
    try {
      const current=readArchive(me.id);
      const next=current.includes(id)?current.filter(x=>x!==id):[...current,id];
      writeArchive(me.id,next);setArchived(next);setArchiveError("");setSelected(null);
    } catch {setArchiveError("Could not save your archive on this device.")}
  }
  useEffect(()=>{
    function synchronize(event:StorageEvent){if(event.key===archiveKey(me.id)||event.key===null)setArchived(readArchive(me.id))}
    window.addEventListener("storage",synchronize);return()=>window.removeEventListener("storage",synchronize)
  },[me.id])
  const typingUsers=Object.entries(typing[selected||0]||{}).filter(([,until])=>until>now).map(([id])=>Number(id));
  const accountMenu=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    if(!showMenu)return;
    function closeOutside(event:MouseEvent){if(event.target instanceof Node&&!accountMenu.current?.contains(event.target))setShowMenu(false)}
    function escape(event:KeyboardEvent){if(event.key==="Escape")setShowMenu(false)}
    document.addEventListener("mousedown",closeOutside);document.addEventListener("keydown",escape);
    return()=>{document.removeEventListener("mousedown",closeOutside);document.removeEventListener("keydown",escape)};
  },[showMenu]);
  const nav=<>{(["chats","archive","contacts"] as const).map((next,i)=><button key={next} aria-label={next[0].toUpperCase()+next.slice(1)} aria-current={view===next?"page":undefined} className={view===next?"active":""} onClick={()=>navigate(next)}><span className="nav-number" aria-hidden="true">0{i+1} // </span>{next}{next==="chats"&&<span className="nav-count"> [{unread}]</span>}</button>)}<button aria-label="Settings" onClick={()=>setModal("settings")}><span className="nav-number" aria-hidden="true">04 // </span>Settings</button></>;
  return <div className={"app-shell "+(selected!==null?"thread-open":"")}>
    <header className="app-header">
      <div className="breadcrumb"><h1>Chat Application</h1><span> // {sectionNumber} // </span><span>{selected!==null?sectionTitle:view==="chats"?"Overview":sectionTitle}</span></div>
      {selected===null&&view==="chats"&&<span className="header-unread">Inbox — {unread} unread</span>}
      <ThemeButton theme={theme} onTheme={onTheme}/>
      <div className="account-menu" ref={accountMenu}>
        <button className="menu-toggle" aria-label="Menu" aria-expanded={showMenu} onClick={()=>setShowMenu(!showMenu)}><Menu size={22}/></button>
        {showMenu&&<div className="account-dropdown">
          <p>{me.display_name}</p><hr/>
          <button onClick={()=>{setShowMenu(false);setModal("settings")}}>Settings</button>
          <button className="danger-text" onClick={()=>{setShowMenu(false);onLogout()}}>Logout</button>
        </div>}
      </div>
    </header>
    <aside className="sidebar">
      <div className="section-number" aria-hidden="true">{sectionNumber}</div>
      <nav className="desktop-nav" aria-label="Main navigation">{nav}</nav>
      <div className="sidebar-people">
        <h2>{selected!==null?"Participants":"Contacts"}</h2>
        {(selected!==null?(detail.data?.members||[]).map(u=>({user:u,id:null})) : contacts.map(c=>({user:c.peer!,id:c.id}))).map(({user,id})=><div key={user.id} className="sidebar-person">{id!==null?<button onClick={()=>select(id)}><span className="initial-box">{initials(user.display_name)}</span><span>{user.display_name}</span></button>:<><span className="initial-box">{user.id===me.id?"YOU":initials(user.display_name)}</span><span>{user.id===me.id?"You":user.display_name}</span></>}</div>)}
        {selected===null&&!contacts.length&&<p className="muted small">No direct contacts yet</p>}
      </div>
      <div className="sidebar-account"><span className="initial-box">{initials(me.display_name)}</span><span>{me.display_name}</span></div>
    </aside>
    {selected!==null&&detail.data?<ChatWindow key={selected} chat={detail.data} me={me} privateKey={privateKey} typingUsers={typingUsers} onTyping={()=>realtime.typing(selected)} onBack={()=>setSelected(null)} onInfo={section=>setModal(section||"info")} onRefresh={()=>refresh(selected)} onArchive={()=>toggleArchive(selected)} archived={archived.includes(selected)}/>:selected!==null?<main className="chat-pane empty-pane">
      <IconButton label="Back to chats" onClick={()=>setSelected(null)}><ArrowLeft size={22}/></IconButton><p role="status">{detail.isLoading?"Opening conversation…":detail.isError?errorText(detail.error):"Opening conversation…"}</p></main>:
      <main className="overview">
        <section className="overview-list">
          <div className="overview-tools"><h2>{sectionTitle}</h2>
            <div className="search"><Search size={16}/><input aria-label="Search conversations" placeholder={view==="contacts"?"Search contacts…":"Search chats…"} value={search} onChange={e=>setSearch(e.target.value)}/>{search&&<IconButton label="Clear search" onClick={()=>setSearch("")}><X size={15}/></IconButton>}</div>
            {view!=="contacts"&&<div className="filter-tabs" aria-label="Filter conversations">{["all","unread","groups"].map(f=><button key={f} onClick={()=>setFilter(f)} aria-pressed={filter===f} className={filter===f?"active":""}>{f[0].toUpperCase()+f.slice(1)}</button>)}</div>}
          </div>
          {view==="archive"&&<p className="archive-note">Archived on this device. New messages stay in the archive.</p>}
          <div className="chat-list">
            {chats.isLoading&&<p className="muted center">Loading conversations…</p>}{chats.isError&&<p className="error center">{errorText(chats.error)}</p>}
            {filtered.map((c,i)=><button className="chat-list-item" key={c.id} onClick={()=>select(c.id)}>
              <span className="chat-list-copy"><span className="list-title"><span className="list-name"><span className="list-index" aria-hidden="true">{String(i+1).padStart(2,"0")} // </span><b>{c.name}</b></span>{view!=="contacts"&&c.last_message&&<time dateTime={c.last_message.created_at}>{new Date(c.last_message.created_at).toDateString()===new Date().toDateString()?time(c.last_message.created_at):date(c.last_message.created_at)}</time>}</span>
              <span className="chat-preview"><span>{view==="contacts"?"@"+c.peer?.username:<>{c.last_message?.sender_id===me.id?"You: ":c.last_message?.sender_name?c.last_message.sender_name+": ":""}<Preview message={c.last_message} privateKey={privateKey} uid={me.id}/></>}</span>{view!=="contacts"&&c.unread>0&&<i className="unread-count" aria-label={c.unread+" unread messages"}>[{String(c.unread).padStart(2,"0")}]</i>}</span></span>
            </button>)}
            {!chats.isLoading&&!chats.isError&&!filtered.length&&<p className="sidebar-empty">{search||filter!=="all"?"No matching conversations":view==="archive"?"No archived conversations":view==="contacts"?"No direct contacts yet":"No conversations yet"}</p>}
          </div>
        </section>
        <section className="overview-summary" aria-label="Inbox summary">
          <div className="summary-body"><div className="unread-display" style={{"--digits":Math.max(2,String(unread).length)} as React.CSSProperties} aria-hidden="true">{String(unread).padStart(2,"0")}</div><div className="summary-copy"><h2>{unread} unread {unread===1?"message":"messages"}</h2><p>{inbox.filter(c=>c.kind==="group").length} group chats · {contacts.length} direct contacts</p></div></div>
          <div className="sidebar-actions"><button className="new-chat" onClick={()=>setModal("direct")}>New Chat <ArrowRight size={18} aria-hidden="true"/></button><button className="new-group" onClick={()=>setModal("group")}>New Group <Plus size={18} aria-hidden="true"/></button></div>
          <footer className="connection"><i className={realtime.connected?"connected":""}/>{realtime.connected?"Connected":"Reconnecting…"}<span><Shield size={13}/> Private</span></footer>
        </section>
        <nav className="mobile-nav" aria-label="Main navigation">{nav}</nav>
      </main>}
    {archiveError&&<div className="archive-error error" role="alert">{archiveError}<IconButton label="Dismiss error" onClick={()=>setArchiveError("")}><X size={15}/></IconButton></div>}
    {(modal==="direct"||modal==="group")&&<NewChat kind={modal} onClose={()=>setModal(null)} onCreated={id=>{refresh(id);select(id)}}/>}
    {modal==="settings"&&<SettingsPanel me={me} theme={theme} onTheme={onTheme} onClose={()=>setModal(null)} onMe={onMe} onLock={onLock} onLogout={onLogout}/>}
    {(modal==="info"||modal==="add"||modal==="leave")&&detail.data&&<ChatInfo chat={detail.data} me={me} focusSection={modal==="add"||modal==="leave"?modal:undefined} onClose={()=>setModal(null)} onChanged={()=>refresh()} onRemoved={()=>remove(detail.data!.id)}/>}
  </div>
}
const IDLE_LOCK_MS = 15 * 60 * 1000;

export default function App() {
  const qc = useQueryClient();
  const [me, setMe] = useState<Me | null>();
  const [sessionError, setSessionError] = useState("");
  const [unlocked, setUnlocked] = useState<{accountId: number; key: PrivateKey} | null>(null);
  const [theme, setTheme] = useState(localStorage.getItem("chat.classic.theme")==="dark"?"dark":"light");
  const accountId = useRef<number | null>(null);
  const sessionCheck = useRef(0);

  const lock = useCallback(() => {
    setUnlocked(null);
    qc.clear();
  }, [qc]);

  const save = useCallback((current: Me | null) => {
    sessionCheck.current++;
    const nextId = current?.id ?? null;
    if (accountId.current !== nextId) {
      accountId.current = nextId;
      lock();
    }
    setMe(current);
    setSessionError("");
  }, [lock]);

  const checkSession = useCallback(async () => {
    const check = ++sessionCheck.current;
    try {
      const current = await api<Me>("/me");
      if (check !== sessionCheck.current) return;
      save(current);
      return current;
    } catch (error) {
      if (check !== sessionCheck.current) return;
      if (error instanceof ApiError && error.status === 401) {
        save(null);
        return null;
      }
      setSessionError(errorText(error));
    }
  }, [save]);

  useEffect(() => {
    void checkSession();
    function checkVisibleSession() {
      if (document.visibilityState === "visible") void checkSession();
    }
    const unsubscribe = onUnauthorized(() => {
      if (accountId.current === null) return;
      save(null);
      void checkSession();
    });
    window.addEventListener("focus", checkVisibleSession);
    document.addEventListener("visibilitychange", checkVisibleSession);
    return () => {
      sessionCheck.current++;
      unsubscribe();
      window.removeEventListener("focus", checkVisibleSession);
      document.removeEventListener("visibilitychange", checkVisibleSession);
    };
  }, [checkSession, save]);

  useEffect(() => {
    if (!unlocked) return;
    let lastActivity = Date.now();
    let timer: number;
    function checkIdle() {
      const remaining = IDLE_LOCK_MS - (Date.now() - lastActivity);
      window.clearTimeout(timer);
      if (remaining <= 0) lock();
      else timer = window.setTimeout(checkIdle, remaining);
    }
    function recordActivity() {
      if (Date.now() - lastActivity < IDLE_LOCK_MS) lastActivity = Date.now();
      checkIdle();
    }

    checkIdle();
    const events = ["pointerdown", "keydown", "wheel"] as const;
    for (const event of events) document.addEventListener(event, recordActivity, {capture: true, passive: true});
    document.addEventListener("visibilitychange", checkIdle);
    window.addEventListener("focus", checkIdle);
    return () => {
      window.clearTimeout(timer);
      for (const event of events) document.removeEventListener(event, recordActivity, true);
      document.removeEventListener("visibilitychange", checkIdle);
      window.removeEventListener("focus", checkIdle);
    };
  }, [unlocked, lock]);

  useEffect(()=>{document.documentElement.dataset.theme=theme;document.querySelector('meta[name="theme-color"]')?.setAttribute("content",theme==="dark"?"#080808":"#ffffff");localStorage.setItem("chat.classic.theme",theme)},[theme]);

  async function logout() {
    try {
      if("serviceWorker" in navigator){const reg=await navigator.serviceWorker.getRegistration();const sub=await reg?.pushManager.getSubscription();if(sub){try{await api("/push/subscribe","DELETE",sub.toJSON())}catch{/* best effort */}await sub.unsubscribe()}}
    } catch {/* logout still required */}
    try {
      await api("/auth/logout","POST");
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) {
        window.alert("Could not sign out. Check your connection and try again.");
        return;
      }
    }
    save(null);
  }

  if (me === undefined) {
    return <div className="auth-page center">{sessionError
      ? <><p className="error">{sessionError}</p><button className="secondary" onClick={()=>checkSession()}>Retry</button></>
      : <p>Loading Chat Application…</p>}</div>;
  }
  if (!me) return <Auth onSuccess={save} theme={theme} onTheme={setTheme}/>;

  function saveAccount(current: Me) {
    if (accountId.current === current.id) save(current);
  }
  if (!unlocked || unlocked.accountId !== me.id) {
    return <KeyGate key={me.id} theme={theme} onTheme={setTheme} me={me} onMe={saveAccount} onSessionCheck={checkSession}
      onUnlocked={key=>{if(accountId.current===me.id)setUnlocked({accountId:me.id,key})}} onLogout={logout}/>;
  }
  return <Messenger key={me.id} me={me} privateKey={unlocked.key} theme={theme} onTheme={setTheme}
    onMe={saveAccount} onLock={lock} onLogout={logout}/>;
}
