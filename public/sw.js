const CACHE='zh-stock-v21l';
const STATIC=['/','/index.html','/manifest.webmanifest','/icon.svg','/apple-touch-icon.png','/icon-192.png','/icon-512.png','/vendor/supabase-2.121.0.js'];
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(CACHE).then(c=>c.addAll(STATIC)).catch(()=>{}));});
self.addEventListener('activate',e=>{e.waitUntil((async()=>{const ks=await caches.keys();await Promise.all(ks.filter(k=>k!==CACHE).map(k=>caches.delete(k)));await self.clients.claim();})());});
self.addEventListener('fetch',e=>{
  const req=e.request;
  if(req.method!=='GET')return;
  const url=new URL(req.url);
  if(url.origin!==self.location.origin)return;
  if(url.pathname.startsWith('/api/'))return;
  const isStatic=STATIC.includes(url.pathname)||req.mode==='navigate';
  if(isStatic){
    /* 外殼檔先用快取立即開啟（Face ID 不必等網路），背景同步更新；新版部署時快取版本號變更會整批換新 */
    const key=req.mode==='navigate'?'/index.html':url.pathname;
    e.respondWith((async()=>{
      const c=await caches.open(CACHE);
      const hit=await c.match(key);
      const net=fetch(req).then(r=>{ if(r&&r.ok) c.put(key,r.clone()); return r; }).catch(()=>null);
      if(hit){ e.waitUntil(net); return hit; }
      const r=await net; if(r) return r;
      return (await c.match('/index.html'))||Response.error();
    })());
    return;
  }
  e.respondWith((async()=>{
    try{ return await fetch(req); }
    catch(err){ const hit=await caches.match(req,{ignoreSearch:true}); if(hit) return hit; throw err; }
  })());
});
