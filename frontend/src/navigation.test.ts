 // @vitest-environment jsdom
import {beforeEach,describe,expect,it} from "vitest";
import {archiveKey,readArchive,writeArchive,inboxChats,unreadCount,dayParts} from "./navigation";
import type {Chat} from "./types";
const chats=[
  {id:1,name:"Team",kind:"group",unread:3,peer:null},
  {id:2,name:"Alice Example",kind:"direct",unread:0,peer:{username:"alice"}},
  {id:3,name:"Bob",kind:"direct",unread:8,peer:{username:"bob"}},
] as Chat[];
beforeEach(()=>localStorage.clear());
describe("editorial inbox",()=>{
  it("separates inbox from archive and counts only visible inbox unread",()=>{
    expect(inboxChats(chats,[3],"chats").map(c=>c.id)).toEqual([1,2]);
    expect(inboxChats(chats,[3],"archive").map(c=>c.id)).toEqual([3]);
    expect(unreadCount(inboxChats(chats,[3],"chats"))).toBe(3);
    expect(unreadCount([])).toBe(0);
  });
  it("keeps all direct contacts available, including archived contacts",()=>{
    expect(inboxChats(chats,[3],"contacts").map(c=>c.id)).toEqual([2,3]);
    expect(inboxChats(chats,[3],"contacts","BOB","groups").map(c=>c.id)).toEqual([3]);
  });
  it("filters by name, username, unread and group type",()=>{
    expect(inboxChats(chats,[],"chats"," alice ")).toEqual([chats[1]]);
    expect(inboxChats(chats,[],"chats","","unread")).toEqual([chats[0],chats[2]]);
    expect(inboxChats(chats,[],"chats","","groups")).toEqual([chats[0]]);
    expect(inboxChats(chats,[],"chats","unknown")).toEqual([]);
  });
  it("stores archive per account and handles invalid or duplicate data",()=>{
    writeArchive(1,[2,3]);
    writeArchive(2,[1]);
    expect(readArchive(1)).toEqual([2,3]);
    expect(readArchive(2)).toEqual([1]);
    expect(readArchive(3)).toEqual([]);
    localStorage.setItem(archiveKey(1),'[2,2,0,-1,"3",4.5,null]');
    expect(readArchive(1)).toEqual([2]);
    localStorage.setItem(archiveKey(1),'broken');
    expect(readArchive(1)).toEqual([]);
    localStorage.setItem(archiveKey(1),'{}');
    expect(readArchive(1)).toEqual([]);
  });
  it("uses the actual local calendar date rather than placeholder numbers",()=>{
    const now=new Date(2026,11,29,12);
    expect(dayParts(new Date(2026,11,29,10).toISOString(),now)).toEqual({number:"29",label:"29 December 2026",day:"Today"});
    expect(dayParts(new Date(2026,10,4,10).toISOString(),now)).toEqual({number:"04",label:"4 November 2026",day:"Wednesday"});
  });
});
