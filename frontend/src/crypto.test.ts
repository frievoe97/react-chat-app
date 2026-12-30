import {afterEach,beforeAll,describe,expect,it,vi} from "vitest";
import * as pgp from "openpgp";
import {createKeys,unlockKey,encryptPayload,decryptPayload,trustedKey,fingerprint} from "./crypto";
import type {Message,Payload} from "./types";
const pass=crypto.randomUUID()+crypto.randomUUID();
const users=["alice","bob","charlie"];
let pairs:Awaited<ReturnType<typeof createKeys>>[];
let keys:pgp.PrivateKey[];
let publicKeys:pgp.Key[];
const payload:Payload={chatId:10,clientId:"client123",senderId:1,text:"A confidential message"};
function envelope(content:string):Message{
  return {id:1,chat_id:10,client_id:"client123",sender_id:1,sender_name:"Alice",sender_public_key:pairs[0].public_key,kind:"encrypted",content,reply_to_id:null,revision:1,created_at:"2026-01-01T00:00:00Z",edited_at:null,deleted_at:null,reactions:[],receipts:null}
}
beforeAll(async()=>{
  pairs=await Promise.all(users.map(u=>createKeys(u,pass)));
  keys=await Promise.all(pairs.map(p=>unlockKey(p.encrypted_private_key,pass,p.public_key)));
  publicKeys=await Promise.all(pairs.map(p=>pgp.readKey({armoredKey:p.public_key})));
},30000);
describe("OpenPGP membership recipient envelopes",()=>{
  it("decrypts signed messages only for the selected recipients",async()=>{
    const cipher=await encryptPayload(payload,[publicKeys[0],publicKeys[1]],keys[0]);
    expect(cipher).not.toContain(payload.text);
    expect(await decryptPayload(envelope(cipher),keys[1],2)).toEqual(payload);
    await expect(decryptPayload(envelope(cipher),keys[2],3)).rejects.toThrow();
  });
  it("an added member can read new messages but a removed member cannot",async()=>{
    const v2=await encryptPayload(payload,[publicKeys[0],publicKeys[2]],keys[0]);
    expect(await decryptPayload(envelope(v2),keys[2],3)).toEqual(payload);
    await expect(decryptPayload(envelope(v2),keys[1],2)).rejects.toThrow();
  });
  it("rejects a wrong signature and a mismatched chat identity",async()=>{
    const malicious=await encryptPayload(payload,[publicKeys[1]],keys[2]);
    await expect(decryptPayload(envelope(malicious),keys[1],2)).rejects.toThrow();
    const cipher=await encryptPayload(payload,[publicKeys[1]],keys[0]);
    await expect(decryptPayload({...envelope(cipher),chat_id:99},keys[1],2)).rejects.toThrow();
  });
  it("rejects incorrect passphrases",async()=>{
    await expect(unlockKey(pairs[0].encrypted_private_key,"wrong",pairs[0].public_key)).rejects.toThrow();
  });
});

afterEach(()=>vi.unstubAllGlobals());

describe("key identity and tampered envelopes",()=>{
  it("rejects a protected key paired with the wrong public identity",async()=>{
    await expect(unlockKey(pairs[0].encrypted_private_key,pass,pairs[1].public_key)).rejects.toThrow("does not match");
  });
  it("rejects an unprotected private key",async()=>{
    await expect(unlockKey(keys[0].armor(),pass,pairs[0].public_key)).rejects.toThrow("Unprotected");
  });
  it("pins fingerprints separately for each local account and rejects key changes",async()=>{
    const store=new Map<string,string>();
    vi.stubGlobal("localStorage",{getItem:(key:string)=>store.get(key)??null,setItem:(key:string,value:string)=>store.set(key,value)});
    const contact={id:7,username:"contact",public_key:pairs[0].public_key};
    await trustedKey(1,contact);
    expect(store.get("messages.key.1.7")).toBe(publicKeys[0].getFingerprint());
    await trustedKey(1,contact);
    await expect(trustedKey(1,{...contact,public_key:pairs[1].public_key})).rejects.toThrow("identity changed");
    await trustedKey(2,{...contact,public_key:pairs[1].public_key});
    expect(store.get("messages.key.2.7")).toBe(publicKeys[1].getFingerprint());
    expect(store.get("messages.key.1.7")).toBe(publicKeys[0].getFingerprint());
  });
  it("rejects missing participant keys and formats fingerprints",async()=>{
    await expect(trustedKey(1,{id:7,username:"contact",public_key:null})).rejects.toThrow("not set up");
    expect((await fingerprint(pairs[0].public_key)).replaceAll(" ","")).toBe(publicKeys[0].getFingerprint().toUpperCase());
  });
  it.each([{client_id:"other-client"},{sender_id:99},{chat_id:100}])("rejects substituted envelope metadata %j",async(fields)=>{
    const encrypted=await encryptPayload(payload,[publicKeys[1]],keys[0]);
    await expect(decryptPayload({...envelope(encrypted),...fields},keys[1],2)).rejects.toThrow("identity");
  });
  it.each([{sender_public_key:null},{sender_id:null}])("rejects an absent sender identity %j",async(fields)=>{
    const encrypted=await encryptPayload(payload,[publicKeys[1]],keys[0]);
    await expect(decryptPayload({...envelope(encrypted),...fields},keys[1],2)).rejects.toThrow("Missing sender identity");
  });
  it("rejects unsigned ciphertext even if the recipient can decrypt it",async()=>{
    const unsigned=await pgp.encrypt({message:await pgp.createMessage({text:JSON.stringify(payload)}),encryptionKeys:[publicKeys[1]],format:"armored"});
    await expect(decryptPayload(envelope(unsigned),keys[1],2)).rejects.toThrow();
  });
  it("rejects a signed but malformed payload",async()=>{
    const encrypted=await pgp.encrypt({message:await pgp.createMessage({text:"not JSON"}),encryptionKeys:[publicKeys[1]],signingKeys:keys[0],format:"armored"});
    await expect(decryptPayload(envelope(encrypted),keys[1],2)).rejects.toThrow();
    const wrongType=await pgp.encrypt({message:await pgp.createMessage({text:JSON.stringify({...payload,text:42})}),encryptionKeys:[publicKeys[1]],signingKeys:keys[0],format:"armored"});
    await expect(decryptPayload(envelope(wrongType),keys[1],2)).rejects.toThrow("identity");
  });
  it("preserves arbitrary Unicode and permits the sender to decrypt their own copy",async()=>{
    const original={...payload,text:"Grüße 👋 こんにちは\nSecond line"};
    const encrypted=await encryptPayload(original,[publicKeys[0],publicKeys[1]],keys[0]);
    expect(await decryptPayload(envelope(encrypted),keys[0],1)).toEqual(original);
    expect(await decryptPayload(envelope(encrypted),keys[1],2)).toEqual(original);
  });
  it("rejects truncated ciphertext",async()=>{
    const encrypted=await encryptPayload(payload,[publicKeys[1]],keys[0]);
    await expect(decryptPayload(envelope(encrypted.slice(0,-100)),keys[1],2)).rejects.toThrow();
  });
});
