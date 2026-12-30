const CACHE='zh-stock-v21o';
/* v21m：伺服器會把 /index.html 轉址到 /，轉址後的回應若被快取並拿來開頁，Safari 會拒絕（Response served by service worker has redirections）。
   外殼一律以 / 為鍵；存入與取出時凡帶轉址標記的回應都重新包成乾淨的回應。 */
const STATIC=['/','/manifest.webmanifest','/icon.svg','/apple-touch-icon.png','/icon-192.png','/icon-512.png','/vendor/supabase-2.121.0.js'];
const clean=async r=>{ if(!r||!r.redirected) return r; const b=await r.blob(); return new Response(b,{status:r.status,statusText:r.statusText,headers:r.headers}); };
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil((async()=>{const c=await caches.open(CACHE);for(const u of STATIC){try{const r=await fetch(u,{cache:'no-store'});if(r.ok)await c.put(u,await clean(r));}catch(_){}}})());});
self.addEventListener('activate',e=>{e.waitUntil((async()=>{const ks=await caches.keys();await Promise.all(ks.filter(k=>k!==CACHE).map(k=>caches.delete(k)));await self.clients.claim();})());});
self.addEventListener('fetch',e=>{
  const req=e.request;
  if(req.method!=='GET')return;
  const url=new URL(req.url);
  if(url.origin!==self.location.origin)return;
  if(url.pathname.startsWith('/api/'))return;
  const nav=req.mode==='navigate'||url.pathname==='/index.html';
  if(nav||STATIC.includes(url.pathname)){
    /* 外殼檔先用快取立即開啟（Face ID 不必等網路），背景同步更新 */
    const key=nav?'/':url.pathname;
    e.respondWith((async()=>{
      const c=await caches.open(CACHE);
      const hit=await c.match(key);
      const net=fetch(nav?'/':req,{cache:'no-store'}).then(async r=>{ if(r&&r.ok){ const k=await clean(r); await c.put(key,k.clone()); return k; } return r; }).catch(()=>null);
      if(hit){ e.waitUntil(net); return clean(hit); }
      const r=await net; if(r) return clean(r);
      return Response.error();
    })());
    return;
  }
  e.respondWith((async()=>{
    try{ return await fetch(req); }
    catch(err){ const hit=await caches.match(req,{ignoreSearch:true}); if(hit) return clean(hit); throw err; }
  })());
});
