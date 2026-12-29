import {afterEach,beforeAll,describe,expect,it,vi} from "vitest";
import * as pgp from "openpgp";
import {createKeys,unlockKey,encryptPayload,decryptPayload,encryptFile,decryptFile,sha256,base64,trustedKey,fingerprint} from "./crypto";
import type {Message,Payload} from "./types";
const pass=crypto.randomUUID()+crypto.randomUUID();
const users=["alice","bob","charlie"];
let pairs:Awaited<ReturnType<typeof createKeys>>[];
let keys:pgp.PrivateKey[];
let publicKeys:pgp.Key[];
const payload:Payload={chatId:10,clientId:"client123",senderId:1,text:"A confidential message"};
function envelope(content:string):Message{
  return {id:1,chat_id:10,client_id:"client123",sender_id:1,sender_name:"Alice",sender_public_key:pairs[0].public_key,kind:"encrypted",content,has_attachment:false,reply_to_id:null,revision:1,created_at:"2026-01-01T00:00:00Z",edited_at:null,deleted_at:null,reactions:[],receipts:null}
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
  it("encrypts attachment bytes and binds a digest",async()=>{
    const file=new File(["data"],"note.txt");
    const bytes=await encryptFile(file,[publicKeys[0],publicKeys[1]],keys[0]);
    expect(base64(bytes)).not.toBe(base64(new TextEncoder().encode("data")));
    expect(await sha256(bytes)).toHaveLength(64);
    const clear=await pgp.decrypt({message:await pgp.readMessage({binaryMessage:bytes}),decryptionKeys:keys[1],verificationKeys:publicKeys[0],expectSigned:true,format:"binary"});
    expect(new TextDecoder().decode(clear.data)).toBe("data");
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

describe("binary attachment encryption",()=>{
  it("round-trips binary bytes including zeros and 0xff",async()=>{
    const original=new Uint8Array([0,255,1,128,42]);
    const encrypted=await encryptFile(new File([original],"binary.bin"),[publicKeys[1]],keys[0]);
    expect(await decryptFile(encrypted,envelope(""),keys[1],2)).toEqual(original);
    await expect(decryptFile(encrypted,envelope(""),keys[2],3)).rejects.toThrow();
  });
  it("rejects an invalid attachment signature and truncated bytes",async()=>{
    const encrypted=await encryptFile(new File(["example"],"file.txt"),[publicKeys[1]],keys[2]);
    await expect(decryptFile(encrypted,envelope(""),keys[1],2)).rejects.toThrow();
    const signed=await encryptFile(new File(["example"],"file.txt"),[publicKeys[1]],keys[0]);
    await expect(decryptFile(signed.slice(0,-20),envelope(""),keys[1],2)).rejects.toThrow();
  });
  it("base64 encodes large inputs without stack overflow and hashes known vectors",async()=>{
    const bytes=Uint8Array.from({length:100000},(_,i)=>i%256);
    expect(Uint8Array.from(atob(base64(bytes)),c=>c.charCodeAt(0))).toEqual(bytes);
    expect(base64(new Uint8Array())).toBe("");
    expect(await sha256(new TextEncoder().encode("abc"))).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  });
});
