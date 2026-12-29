import {useEffect,useRef,useState} from "react";
export type Event = {type:string;chat_id?:number;user_id?:number;sender_id?:number;message_id?:number;new_message?:boolean};
export function useRealtime(enabled:boolean,onEvent:(event:Event)=>void,onReconnect:()=>void){
  const [connected,setConnected]=useState(false);
  const socket=useRef<WebSocket|null>(null);
  const callback=useRef(onEvent);callback.current=onEvent;
  const reconnect=useRef(onReconnect);reconnect.current=onReconnect;
  useEffect(()=>{
    if(!enabled)return;
    let stopped=false,attempt=0,timer:number|undefined,heartbeat:number|undefined;
    function open(){
      if(stopped)return;
      const ws=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+"/ws");
      socket.current=ws;
      const current=()=>!stopped&&socket.current===ws;
      ws.onopen=()=>{if(!current())return;attempt=0;setConnected(true);reconnect.current();heartbeat=window.setInterval(()=>{if(ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify({type:"ping"}))},20000)};
      ws.onmessage=e=>{if(!current())return;try{callback.current(JSON.parse(e.data))}catch{/* ignored */}};
      ws.onclose=()=>{if(!current())return;socket.current=null;clearInterval(heartbeat);setConnected(false);if(!stopped){timer=window.setTimeout(open,Math.min(30000,1000*2**attempt++))}};
      ws.onerror=()=>{if(current())ws.close()};
    }
    open();
    return()=>{stopped=true;clearTimeout(timer);clearInterval(heartbeat);socket.current?.close();socket.current=null;setConnected(false)}
  },[enabled]);
  const typing=(chatId:number)=>{if(socket.current?.readyState===WebSocket.OPEN)socket.current.send(JSON.stringify({type:"typing",chat_id:chatId}))};
  return {connected,typing};
}
