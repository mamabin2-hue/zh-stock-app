const CACHE='zh-stock-v21e';
self.addEventListener('install',e=>{self.skipWaiting();});
self.addEventListener('activate',e=>{e.waitUntil((async()=>{const ks=await caches.keys();await Promise.all(ks.filter(k=>k!==CACHE).map(k=>caches.delete(k)));await self.clients.claim();})());});
self.addEventListener('fetch',e=>{
  const req=e.request;
  if(req.method!=='GET')return;
  const url=new URL(req.url);
  if(url.origin!==self.location.origin)return;
  if(url.pathname.startsWith('/api/'))return;
  e.respondWith((async()=>{
    try{
      const r=await fetch(req);
      if(r&&r.ok&&['/','/index.html','/manifest.webmanifest','/icon.svg','/apple-touch-icon.png','/icon-192.png','/icon-512.png'].includes(url.pathname)){const c=await caches.open(CACHE);c.put(url.pathname,r.clone());}
      return r;
    }catch(err){
      const hit=await caches.match(req,{ignoreSearch:true});
      if(hit)return hit;
      if(req.mode==='navigate'){const idx=await caches.match('index.html')||await caches.match('./');if(idx)return idx;}
      throw err;
    }
  })());
});
