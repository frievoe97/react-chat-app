import * as pgp from "openpgp";
import type { User, Message, Payload } from "./types";
export type PrivateKey = pgp.PrivateKey;

export async function createKeys(username:string,passphrase:string){
  const pair=await pgp.generateKey({type:"ecc",userIDs:[{name:username}],passphrase,format:"armored"});
  return {public_key:pair.publicKey,encrypted_private_key:pair.privateKey};
}
export async function unlockKey(armoredKey:string,passphrase:string,publicKey:string){
  const key=await pgp.readPrivateKey({armoredKey});
  if(key.isDecrypted())throw new Error("Unprotected key rejected.");
  const unlocked=await pgp.decryptKey({privateKey:key,passphrase});
  if(unlocked.getFingerprint()!==(await pgp.readKey({armoredKey:publicKey})).getFingerprint())throw new Error("Encryption key does not match the public key.");
  return unlocked;
}
export async function trustedKey(uid:number,user:Pick<User,"id"|"username"|"public_key">){
  if(!user.public_key)throw new Error("A participant has not set up encryption.");
  const key=await pgp.readKey({armoredKey:user.public_key});
  const slot="messages.key."+uid+"."+user.id;
  const fingerprint=key.getFingerprint();
  if(typeof localStorage!=="undefined"){
    const old=localStorage.getItem(slot);
    if(old && old!==fingerprint)throw new Error("Encryption identity changed for "+user.username+". Verify the fingerprint before trusting this contact.");
    localStorage.setItem(slot,fingerprint);
  }
  return key;
}
export async function fingerprint(publicKey:string){
  return (await pgp.readKey({armoredKey:publicKey})).getFingerprint().toUpperCase().match(/.{1,4}/g)?.join(" ")||"";
}
export async function encryptPayload(payload:Payload,recipients:pgp.Key[],key:PrivateKey){
  return pgp.encrypt({message:await pgp.createMessage({text:JSON.stringify(payload)}),encryptionKeys:recipients,signingKeys:key,format:"armored"});
}
export async function decryptPayload(message:Message,key:PrivateKey,uid:number):Promise<Payload>{
  if(!message.sender_public_key||!message.sender_id)throw new Error("Missing sender identity.");
  const verification=await trustedKey(uid,{id:message.sender_id,username:message.sender_name||"sender",public_key:message.sender_public_key});
  const result=await pgp.decrypt({message:await pgp.readMessage({armoredMessage:message.content}),decryptionKeys:key,verificationKeys:verification,expectSigned:true,format:"utf8"});
  await Promise.all(result.signatures.map(s=>s.verified));
  const parsed=JSON.parse(result.data) as Payload;
  if(parsed.chatId!==message.chat_id || parsed.clientId!==message.client_id || parsed.senderId!==message.sender_id || typeof parsed.text!=="string")throw new Error("Message identity does not match its encrypted envelope.");
  return parsed;
}
export async function encryptFile(file:File,recipients:pgp.Key[],key:PrivateKey){
  return pgp.encrypt({message:await pgp.createMessage({binary:new Uint8Array(await file.arrayBuffer())}),encryptionKeys:recipients,signingKeys:key,format:"binary"});
}
export async function decryptFile(bytes:Uint8Array,message:Message,key:PrivateKey,uid:number){
  const verification=await trustedKey(uid,{id:message.sender_id!,username:message.sender_name||"sender",public_key:message.sender_public_key});
  const result=await pgp.decrypt({message:await pgp.readMessage({binaryMessage:bytes}),decryptionKeys:key,verificationKeys:verification,expectSigned:true,format:"binary"});
  await Promise.all(result.signatures.map(s=>s.verified));
  return result.data;
}
export function base64(bytes:Uint8Array){
  let text="";
  for(let i=0;i<bytes.length;i+=0x8000)text+=String.fromCharCode(...bytes.subarray(i,i+0x8000));
  return btoa(text);
}
export async function sha256(bytes:Uint8Array){
  const digest=await crypto.subtle.digest("SHA-256",new Uint8Array(bytes));
  return Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,"0")).join("");
}
