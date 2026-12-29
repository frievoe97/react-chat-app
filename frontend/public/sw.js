/* Do not cache API responses or plaintext. Static app shell is network-first. */
self.addEventListener("install",()=>self.skipWaiting());
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
self.addEventListener("push",event=>{
  let data={};try{data=event.data.json()}catch{}
  event.waitUntil(self.registration.showNotification(data.title||"Messages",{body:data.body||"You have a new message.",icon:"/icon-192.png",tag:"messages",data:{url:"/"}}));
});
self.addEventListener("notificationclick",event=>{
  event.notification.close();
  event.waitUntil(self.clients.matchAll({type:"window",includeUncontrolled:true}).then(clients=>{for(const client of clients){if(client.url.startsWith(self.location.origin))return client.focus()}return self.clients.openWindow("/")}));
});
