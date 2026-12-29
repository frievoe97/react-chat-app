// @vitest-environment jsdom
import {act,cleanup,renderHook} from "@testing-library/react";
import {afterEach,beforeEach,describe,expect,it,vi} from "vitest";
import {useRealtime} from "./realtime";

class FakeSocket {
  static OPEN=1;
  static instances:FakeSocket[]=[];
  readyState=0;
  onopen:(()=>void)|null=null;
  onclose:(()=>void)|null=null;
  onerror:(()=>void)|null=null;
  onmessage:((event:{data:string})=>void)|null=null;
  send=vi.fn();
  constructor(public url:string){FakeSocket.instances.push(this)}
  open(){this.readyState=1;this.onopen?.()}
  close(){this.readyState=3;this.onclose?.()}
  receive(data:string){this.onmessage?.({data})}
}
beforeEach(()=>{
  vi.useFakeTimers();
  FakeSocket.instances=[];
  vi.stubGlobal("WebSocket",FakeSocket);
});
afterEach(()=>{
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("realtime socket lifecycle",()=>{
  it("does not open a socket while disabled",()=>{
    const {result}=renderHook(()=>useRealtime(false,vi.fn(),vi.fn()));
    expect(FakeSocket.instances).toHaveLength(0);
    expect(result.current.connected).toBe(false);
    result.current.typing(123);
  });
  it("reports connection, routes events and sends typing and heartbeat",()=>{
    const event=vi.fn(),reconnect=vi.fn();
    const {result}=renderHook(()=>useRealtime(true,event,reconnect));
    const socket=FakeSocket.instances[0];
    expect(socket.url).toMatch(/^ws:\/\/.+\/ws$/);
    result.current.typing(123);
    expect(socket.send).not.toHaveBeenCalled();
    act(()=>socket.open());
    expect(result.current.connected).toBe(true);
    expect(reconnect).toHaveBeenCalledOnce();
    result.current.typing(123);
    expect(socket.send).toHaveBeenCalledWith(JSON.stringify({type:"typing",chat_id:123}));
    act(()=>socket.receive('{"type":"messages","chat_id":123}'));
    expect(event).toHaveBeenCalledWith({type:"messages",chat_id:123});
    act(()=>socket.receive("malformed"));
    expect(event).toHaveBeenCalledOnce();
    act(()=>vi.advanceTimersByTime(20000));
    expect(socket.send).toHaveBeenLastCalledWith('{"type":"ping"}');
  });
  it("reconnects with backoff and resets it after a successful connection",()=>{
    const {result}=renderHook(()=>useRealtime(true,vi.fn(),vi.fn()));
    act(()=>FakeSocket.instances[0].close());
    expect(result.current.connected).toBe(false);
    act(()=>vi.advanceTimersByTime(999));
    expect(FakeSocket.instances).toHaveLength(1);
    act(()=>vi.advanceTimersByTime(1));
    expect(FakeSocket.instances).toHaveLength(2);
    act(()=>FakeSocket.instances[1].close());
    act(()=>vi.advanceTimersByTime(1999));
    expect(FakeSocket.instances).toHaveLength(2);
    act(()=>vi.advanceTimersByTime(1));
    expect(FakeSocket.instances).toHaveLength(3);
    act(()=>FakeSocket.instances[2].open());
    act(()=>FakeSocket.instances[2].onerror?.());
    act(()=>vi.advanceTimersByTime(1000));
    expect(FakeSocket.instances).toHaveLength(4);
  });
  it("cleans up timers on logout and ignores late socket events",()=>{
    const event=vi.fn(),reconnect=vi.fn();
    const {result,rerender}=renderHook(({enabled})=>useRealtime(enabled,event,reconnect),{initialProps:{enabled:true}});
    const socket=FakeSocket.instances[0];
    act(()=>socket.open());
    rerender({enabled:false});
    expect(result.current.connected).toBe(false);
    act(()=>socket.open());
    act(()=>socket.receive('{"type":"messages"}'));
    act(()=>vi.advanceTimersByTime(60000));
    expect(result.current.connected).toBe(false);
    expect(FakeSocket.instances).toHaveLength(1);
    expect(reconnect).toHaveBeenCalledOnce();
    expect(event).not.toHaveBeenCalled();
    expect(socket.send).not.toHaveBeenCalled();
  });
  it("uses the current callbacks after rerender rather than stale closures",()=>{
    const first=vi.fn(),next=vi.fn(),connect=vi.fn();
    const {rerender}=renderHook(({event})=>useRealtime(true,event,connect),{initialProps:{event:first}});
    const socket=FakeSocket.instances[0];
    rerender({event:next});
    act(()=>socket.receive('{"type":"receipt"}'));
    expect(first).not.toHaveBeenCalled();
    expect(next).toHaveBeenCalledWith({type:"receipt"});
    expect(FakeSocket.instances).toHaveLength(1);
  });
});
