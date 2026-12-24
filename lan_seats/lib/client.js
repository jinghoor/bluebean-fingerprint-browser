// lan-seats: DSH owns the entry and plugin lifecycle. BlueBean hosts its
// same-origin management document in a separate, browser-owned window.
// Official DSH files and the currently selected conversation stay untouched.
window.__ModuleLoader__.load({
  id: 'lan-seats',
  factory: (require) => {
    const module = { exports: {} };
    const exports = module.exports;

    const React = require('react');
    const h = React.createElement;

    const BASE = 'http://127.0.0.1:8799';
    const TOKEN = '__BLUEBEAN_BRIDGE_TOKEN_INJECTED_AT_RUNTIME__';
    const BLUEBEAN_VERSION = '1.1.5'; // Synchronized with bluebean_version.VERSION at runtime.

    function createProjectLink() {
      const link = document.createElement('a');
      link.href = 'https://github.com/jinghoor/bluebean-fingerprint-browser';
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.title = '在 GitHub 查看蓝豆指纹浏览器';
      link.setAttribute('aria-label', link.title);
      link.style.cssText = 'display:inline-grid;place-items:center;justify-self:start;width:28px;height:28px;border-radius:6px;color:var(--dsw-alias-text-primary,inherit);background:var(--dsw-alias-border-l2,rgba(128,128,128,.12))';

      const svgNamespace = 'http://www.w3.org/2000/svg';
      const icon = document.createElementNS(svgNamespace, 'svg');
      icon.setAttribute('viewBox', '0 0 16 16');
      icon.setAttribute('width', '16');
      icon.setAttribute('height', '16');
      icon.setAttribute('aria-hidden', 'true');
      const mark = document.createElementNS(svgNamespace, 'path');
      mark.setAttribute('fill', 'currentColor');
      mark.setAttribute('d', 'M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.65 7.65 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8Z');
      icon.append(mark);
      link.append(icon);
      return link;
    }

    function ProductInfo() {
      return h('div', { 'data-lan-product-info': '', style: { display: 'grid', gap: 5, fontSize: 12, lineHeight: '18px', userSelect: 'text' } },
        h('div', { style: { fontWeight: 600, color: 'var(--dsw-alias-text-primary,inherit)' } }, '蓝豆指纹浏览器 v' + BLUEBEAN_VERSION),
        h('div', { style: { color: 'var(--dsw-alias-text-secondary,#687386)', overflowWrap: 'anywhere' } }, '联系邮箱：277030704@qq.com'));
    }

    function installProductInfo(ctx) {
      // The account launcher owns a fixed menu with no additive slot.
      // Mount BlueBean's footer alongside the native actions.
      ctx.effect(() => {
        let queued = 0;
        const decorate = () => {
          queued = 0;
          for (const menu of document.querySelectorAll('[role="menu"]')) {
            if (!menu.querySelector('[role="menuitem"][aria-keyshortcuts="Control+Alt+,"]') || menu.querySelector('[data-lan-product-menu-info]')) continue;
            const footer = document.createElement('div');
            footer.setAttribute('data-lan-product-menu-info', '');
            footer.style.cssText = 'display:grid;gap:5px;margin:6px 6px 2px;padding:10px 8px 6px;border-top:1px solid var(--dsw-alias-border-l2,rgba(128,128,128,.2));font-size:12px;line-height:18px;user-select:text;min-width:220px;max-width:calc(100vw - 60px);box-sizing:border-box';
            const title = document.createElement('div');
            title.textContent = '蓝豆指纹浏览器 v' + BLUEBEAN_VERSION;
            title.style.fontWeight = '600';
            const author = document.createElement('div');
            author.textContent = '联系邮箱：277030704@qq.com';
            author.style.cssText = 'color:var(--dsw-alias-text-secondary,#687386);overflow-wrap:anywhere';
            footer.append(title, createProjectLink(), author);
            (menu.querySelector('[role="presentation"]') || menu).append(footer);
          }
        };
        const observer = new MutationObserver(() => { if (!queued) queued = requestAnimationFrame(decorate); });
        // DSH portals this menu directly into body. Avoid observing chat/message
        // changes; only portal mount/unmount needs decoration.
        observer.observe(document.body, { childList: true });
        decorate();
        return () => {
          observer.disconnect();
          if (queued) cancelAnimationFrame(queued);
          document.querySelectorAll('[data-lan-product-menu-info]').forEach(node => node.remove());
        };
      }, 'lan-seats: product information in account settings menu');
      ctx.slots.inject('settings.general.item', () => ctx.slots.register(
        { name: 'settings.general.item', id: 'bluebean-product-info', order: 1000 }, ProductInfo));
    }

    async function call(path, body) {
      const response = await fetch(`${BASE}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${TOKEN}` },
        body: JSON.stringify(body ?? {}),
        signal: AbortSignal.timeout(path === MANAGE + 'proxy-library' || path === MANAGE + 'resources' || path === MANAGE + 'save' ? 180000 : path === MANAGE + 'proxy-test' ? 45000 : path === MANAGE + 'status' ? 8000 : path === '/v1/lan/session-scope' ? 15000 : 30000),
      });
      return response.json().catch(() => ({ ok: false, error: 'bad json' }));
    }

    const MANAGE = '/v1/lan/manage/';
    // Reuse the management page's successful list read in the sidebar. Saving,
    // editing or removing an environment must not require toggling the sidebar
    // or starting another round of browser/proxy detection.
    const environmentCatalogEvents = new EventTarget();
    const environmentGroups=(envs,layout)=>[...new Set([...(layout.groups||[]),...envs.map(row=>row.group).filter(Boolean)])];
    function groupTree(groups,layout){
      const labels=new Map(Object.entries(layout.group_labels||{}));
      const parents=new Map(Object.entries(layout.group_parents||{}));
      const children=new Map(groups.filter(key=>!parents.has(key)).map(key=>[key,[]]));
      const label=key=>labels.get(key)||key||'未分组';
      const path=key=>parents.has(key)?label(parents.get(key))+' / '+label(key):label(key);
      for(const key of groups)children.get(parents.get(key))?.push(key);
      const roots=[...children.keys()];
      const ordered=roots.flatMap(key=>[key,...children.get(key)]);
      return {roots,children,parents,labels,label,path,ordered};
    }
    const environmentNameCollator=new Intl.Collator('zh-CN',{numeric:true});
    const compareEnvironmentNames=(a,b)=>environmentNameCollator.compare(a.display_name,b.display_name);
    const environmentLabel=e=>e.display_name&&e.display_name!==e.env_id?e.display_name+' · '+e.env_id:e.env_id;
    const EMPTY_ENV_LAYOUT={},EMPTY_COLLAPSED_GROUPS=[];
    const manualEnvironmentCompare=layout=>{
      const positions=new Map((layout.order||[]).map((id,index)=>[id,index]));
      return (a,b)=>(positions.get(a.env_id)??Infinity)-(positions.get(b.env_id)??Infinity)||compareEnvironmentNames(a,b);
    };
    const environmentOrderAfterMove=(envs,id,anchor,after)=>{
      const order=envs.map(row=>row.env_id).filter(key=>key!==id);
      const index=order.indexOf(anchor);
      order.splice(index<0?order.length:index+Number(after),0,id);
      return order;
    };
    const UNKNOWN_STATUS={state:'unknown',label:'状态未知',network:'unchecked'};
    // A single lightweight poll is shared by both visible environment views.
    const runtimeStatus=(()=>{
      const listeners=new Set(), documents=new Map();let data={states:{}},timer=null,pending=null,version=0,failures=0,paused=0;
      const POLL_MS=15000;
      const visible=()=>[...documents.values()].some(doc=>!doc.hidden);
      const emit=()=>listeners.forEach(fn=>fn(data));
      const schedule=()=>{
        clearTimeout(timer);
        if(paused||!listeners.size||!visible())return;
        // Recover quickly if the first status check raced startup. Back off
        // when the browser is actually unavailable, including offline replies.
        const delay=failures?Math.min(30000,800*2**Math.min(6,failures-1)):
          Object.values(data.states).some(s=>s?.state==='agent-running')?2000:POLL_MS;
        timer=setTimeout(poll,delay);
      };
      const poll=(fresh=false)=>{
        if(paused||!listeners.size||!visible())return;
        if(pending)return pending;
        const generation=version;
        pending=(async()=>{
          try{
            const reply=await call(MANAGE+'status',fresh?{fresh:true}:{});
            if(!reply.ok||!reply.states||reply.live_status==='offline')throw Error('status unavailable');
            if(generation!==version)return;
            failures=0;
            // Ignore the observation timestamp when the UI has not changed.
            const {checked_at,...next}=reply;
            if(!same(next,data)){data=next;emit();}
          }catch{
            if(generation!==version)return;
            failures++;
            if(data.live_status!=='offline'){data={...data,live_status:'offline'};emit();}
          }finally{
            pending=null;
            if(version!==generation)poll(true);else schedule();
          }
        })();
        return pending;
      };
      const visibility=()=>{clearTimeout(timer);if(visible())poll();};
      return {
        subscribe(fn, doc=document){
          const first=!listeners.size,wasVisible=visible();
          if(![...documents.values()].includes(doc))doc.addEventListener('visibilitychange',visibility);
          listeners.add(fn);documents.set(fn,doc);fn(data);
          if(first||!wasVisible||doc!==document)poll(doc!==document);
          return ()=>{
            listeners.delete(fn);documents.delete(fn);
            if(![...documents.values()].includes(doc))doc.removeEventListener('visibilitychange',visibility);
            if(!listeners.size)clearTimeout(timer);
          };
        },
        invalidate(){version++;clearTimeout(timer);if(!pending)poll(true);},
        setActive(active,active_session=''){data={...data,active,active_session,live_status:data.live_status||'ready'};emit();},
        pause(){paused++;clearTimeout(timer);},
        resume(delay=1200){paused=Math.max(0,paused-1);if(!paused&&listeners.size&&visible()){clearTimeout(timer);timer=setTimeout(poll,delay);}},
      };
    })();
    function statusCopy(s=UNKNOWN_STATUS){
      const active=s.agent_active_count||0,completed=s.agent_completed_count||0,failed=s.agent_failed_count||0;
      const warnings=[s.network_warning&&s.state!=='network-error'?'网络异常':'',s.agent_warning?(failed?failed+'项失败':'上次 Agent 操作失败'):''].filter(Boolean);
      const label=s.state==='agent-running'&&active>1?'Agent '+active+'项进行中':s.label||'状态未知';
      const text=[label,...warnings].join(' · ');
      const counts=active+completed+failed>1?'浏览器操作：'+active+' 项进行中，'+completed+' 项完成，'+failed+' 项失败':'';
      const detail=[text,counts,s.state==='unknown'?'暂时无法读取浏览器实时状态':'',s.state==='agent-complete'?'本次浏览器操作已完成；关闭环境后清除标记':'',s.running&&s.network==='unchecked'?'网络尚未检测':''].filter(Boolean).join('；');
      return {text,detail};
    }
    function RuntimeIndicator({status=UNKNOWN_STATUS}){
      const copy=statusCopy(status);
      return h('span',{className:'lan-runtime-indicator','data-state':status.state,'data-tip':copy.detail,'aria-label':copy.detail},h('i',{className:'lan-env-sidebar-dot','data-state':status.state,'aria-hidden':true}),h('span',{'data-warning':!!status.network_warning},copy.text));
    }
    // BEGIN VENDORED PLATFORM ICONS
    const PLATFORM_ICONS = {
      "facebook": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%230866FF%22%20d%3D%22M9.101%2023.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085%201.848-5.978%205.858-5.978.401%200%20.955.042%201.468.103a8.68%208.68%200%200%201%201.141.195v3.325a8.623%208.623%200%200%200-.653-.036%2026.805%2026.805%200%200%200-.733-.009c-.707%200-1.259.096-1.675.309a1.686%201.686%200%200%200-.679.622c-.258.42-.374.995-.374%201.752v1.297h3.919l-.386%202.103-.287%201.564h-3.246v8.245C19.396%2023.238%2024%2018.179%2024%2012.044c0-6.627-5.373-12-12-12s-12%205.373-12%2012c0%205.628%203.874%2010.35%209.101%2011.647Z%22%2F%3E%3C%2Fsvg%3E",
      "instagram": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23E4405F%22%20d%3D%22M7.0301.084c-1.2768.0602-2.1487.264-2.911.5634-.7888.3075-1.4575.72-2.1228%201.3877-.6652.6677-1.075%201.3368-1.3802%202.127-.2954.7638-.4956%201.6365-.552%202.914-.0564%201.2775-.0689%201.6882-.0626%204.947.0062%203.2586.0206%203.6671.0825%204.9473.061%201.2765.264%202.1482.5635%202.9107.308.7889.72%201.4573%201.388%202.1228.6679.6655%201.3365%201.0743%202.1285%201.38.7632.295%201.6361.4961%202.9134.552%201.2773.056%201.6884.069%204.9462.0627%203.2578-.0062%203.668-.0207%204.9478-.0814%201.28-.0607%202.147-.2652%202.9098-.5633.7889-.3086%201.4578-.72%202.1228-1.3881.665-.6682%201.0745-1.3378%201.3795-2.1284.2957-.7632.4966-1.636.552-2.9124.056-1.2809.0692-1.6898.063-4.948-.0063-3.2583-.021-3.6668-.0817-4.9465-.0607-1.2797-.264-2.1487-.5633-2.9117-.3084-.7889-.72-1.4568-1.3876-2.1228C21.2982%201.33%2020.628.9208%2019.8378.6165%2019.074.321%2018.2017.1197%2016.9244.0645%2015.6471.0093%2015.236-.005%2011.977.0014%208.718.0076%208.31.0215%207.0301.0839m.1402%2021.6932c-1.17-.0509-1.8053-.2453-2.2287-.408-.5606-.216-.96-.4771-1.3819-.895-.422-.4178-.6811-.8186-.9-1.378-.1644-.4234-.3624-1.058-.4171-2.228-.0595-1.2645-.072-1.6442-.079-4.848-.007-3.2037.0053-3.583.0607-4.848.05-1.169.2456-1.805.408-2.2282.216-.5613.4762-.96.895-1.3816.4188-.4217.8184-.6814%201.3783-.9003.423-.1651%201.0575-.3614%202.227-.4171%201.2655-.06%201.6447-.072%204.848-.079%203.2033-.007%203.5835.005%204.8495.0608%201.169.0508%201.8053.2445%202.228.408.5608.216.96.4754%201.3816.895.4217.4194.6816.8176.9005%201.3787.1653.4217.3617%201.056.4169%202.2263.0602%201.2655.0739%201.645.0796%204.848.0058%203.203-.0055%203.5834-.061%204.848-.051%201.17-.245%201.8055-.408%202.2294-.216.5604-.4763.96-.8954%201.3814-.419.4215-.8181.6811-1.3783.9-.4224.1649-1.0577.3617-2.2262.4174-1.2656.0595-1.6448.072-4.8493.079-3.2045.007-3.5825-.006-4.848-.0608M16.953%205.5864A1.44%201.44%200%201%200%2018.39%204.144a1.44%201.44%200%200%200-1.437%201.4424M5.8385%2012.012c.0067%203.4032%202.7706%206.1557%206.173%206.1493%203.4026-.0065%206.157-2.7701%206.1506-6.1733-.0065-3.4032-2.771-6.1565-6.174-6.1498-3.403.0067-6.156%202.771-6.1496%206.1738M8%2012.0077a4%204%200%201%201%204.008%203.9921A3.9996%203.9996%200%200%201%208%2012.0077%22%2F%3E%3C%2Fsvg%3E",
      "tiktok": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20256%20290%22%3E%3Cpath%20fill%3D%22%23ff004f%22%20d%3D%22M189.72%20104.421c18.678%2013.345%2041.56%2021.197%2066.273%2021.197v-47.53a67%2067%200%200%201-13.918-1.456v37.413c-24.711%200-47.59-7.851-66.272-21.195v96.996c0%2048.523-39.356%2087.855-87.9%2087.855c-18.113%200-34.949-5.473-48.934-14.86c15.962%2016.313%2038.222%2026.432%2062.848%2026.432c48.548%200%2087.905-39.332%2087.905-87.857v-96.995zm17.17-47.952c-9.546-10.423-15.814-23.893-17.17-38.785v-6.113h-13.189c3.32%2018.927%2014.644%2035.097%2030.358%2044.898M69.673%20225.607a40%2040%200%200%201-8.203-24.33c0-22.192%2018.001-40.186%2040.21-40.186a40.3%2040.3%200%200%201%2012.197%201.883v-48.593c-4.61-.631-9.262-.9-13.912-.801v37.822a40.3%2040.3%200%200%200-12.203-1.882c-22.208%200-40.208%2017.992-40.208%2040.187c0%2015.694%208.997%2029.281%2022.119%2035.9%22%2F%3E%3Cpath%20d%3D%22M175.803%2092.849c18.683%2013.344%2041.56%2021.195%2066.272%2021.195V76.631c-13.794-2.937-26.005-10.141-35.186-20.162c-15.715-9.802-27.038-25.972-30.358-44.898h-34.643v189.843c-.079%2022.132-18.049%2040.052-40.21%2040.052c-13.058%200-24.66-6.221-32.007-15.86c-13.12-6.618-22.118-20.206-22.118-35.898c0-22.193%2018-40.187%2040.208-40.187c4.255%200%208.356.662%2012.203%201.882v-37.822c-47.692.985-86.047%2039.933-86.047%2087.834c0%2023.912%209.551%2045.589%2025.053%2061.428c13.985%209.385%2030.82%2014.86%2048.934%2014.86c48.545%200%2087.9-39.335%2087.9-87.857z%22%2F%3E%3Cpath%20fill%3D%22%2300f2ea%22%20d%3D%22M242.075%2076.63V66.516a66.3%2066.3%200%200%201-35.186-10.047a66.47%2066.47%200%200%200%2035.186%2020.163M176.53%2011.57a68%2068%200%200%201-.728-5.457V0h-47.834v189.845c-.076%2022.13-18.046%2040.05-40.208%2040.05a40.06%2040.06%200%200%201-18.09-4.287c7.347%209.637%2018.949%2015.857%2032.007%2015.857c22.16%200%2040.132-17.918%2040.21-40.05V11.571zM99.966%20113.58v-10.769a89%2089%200%200%200-12.061-.818C39.355%20101.993%200%20141.327%200%20189.845c0%2030.419%2015.467%2057.227%2038.971%2072.996c-15.502-15.838-25.053-37.516-25.053-61.427c0-47.9%2038.354-86.848%2086.048-87.833%22%2F%3E%3C%2Fsvg%3E",
      "x": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23000000%22%20d%3D%22M18.901%201.153h3.68l-8.04%209.19L24%2022.846h-7.406l-5.8-7.584-6.638%207.584H.474l8.6-9.83L0%201.154h7.594l5.243%206.932ZM17.61%2020.644h2.039L6.486%203.24H4.298Z%22%2F%3E%3C%2Fsvg%3E",
      "youtube": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20256%20180%22%3E%3Cpath%20fill%3D%22red%22%20d%3D%22M250.346%2028.075A32.18%2032.18%200%200%200%20227.69%205.418C207.824%200%20127.87%200%20127.87%200S47.912.164%2028.046%205.582A32.18%2032.18%200%200%200%205.39%2028.24c-6.009%2035.298-8.34%2089.084.165%20122.97a32.18%2032.18%200%200%200%2022.656%2022.657c19.866%205.418%2099.822%205.418%2099.822%205.418s79.955%200%2099.82-5.418a32.18%2032.18%200%200%200%2022.657-22.657c6.338-35.348%208.291-89.1-.164-123.134%22%2F%3E%3Cpath%20fill%3D%22%23fff%22%20d%3D%22m102.421%20128.06l66.328-38.418l-66.328-38.418z%22%2F%3E%3C%2Fsvg%3E",
      "linkedin": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%230A66C2%22%20d%3D%22M20.447%2020.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853%200-2.136%201.445-2.136%202.939v5.667H9.351V9h3.414v1.561h.046c.477-.9%201.637-1.85%203.37-1.85%203.601%200%204.267%202.37%204.267%205.455v6.286zM5.337%207.433c-1.144%200-2.063-.926-2.063-2.065%200-1.138.92-2.063%202.063-2.063%201.14%200%202.064.925%202.064%202.063%200%201.139-.925%202.065-2.064%202.065zm1.782%2013.019H3.555V9h3.564v11.452zM22.225%200H1.771C.792%200%200%20.774%200%201.729v20.542C0%2023.227.792%2024%201.771%2024h20.451C23.2%2024%2024%2023.227%2024%2022.271V1.729C24%20.774%2023.2%200%2022.222%200h.003z%22%2F%3E%3C%2Fsvg%3E",
      "pinterest": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23BD081C%22%20d%3D%22M12.017%200C5.396%200%20.029%205.367.029%2011.987c0%205.079%203.158%209.417%207.618%2011.162-.105-.949-.199-2.403.041-3.439.219-.937%201.406-5.957%201.406-5.957s-.359-.72-.359-1.781c0-1.663.967-2.911%202.168-2.911%201.024%200%201.518.769%201.518%201.688%200%201.029-.653%202.567-.992%203.992-.285%201.193.6%202.165%201.775%202.165%202.128%200%203.768-2.245%203.768-5.487%200-2.861-2.063-4.869-5.008-4.869-3.41%200-5.409%202.562-5.409%205.199%200%201.033.394%202.143.889%202.741.099.12.112.225.085.345-.09.375-.293%201.199-.334%201.363-.053.225-.172.271-.401.165-1.495-.69-2.433-2.878-2.433-4.646%200-3.776%202.748-7.252%207.92-7.252%204.158%200%207.392%202.967%207.392%206.923%200%204.135-2.607%207.462-6.233%207.462-1.214%200-2.354-.629-2.758-1.379l-.749%202.848c-.269%201.045-1.004%202.352-1.498%203.146%201.123.345%202.306.535%203.55.535%206.607%200%2011.985-5.365%2011.985-11.987C23.97%205.39%2018.592.026%2011.985.026L12.017%200z%22%2F%3E%3C%2Fsvg%3E",
      "amazon": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23FF9900%22%20d%3D%22M.045%2018.02c.072-.116.187-.124.348-.022%203.636%202.11%207.594%203.166%2011.87%203.166%202.852%200%205.668-.533%208.447-1.595l.315-.14c.138-.06.234-.1.293-.13.226-.088.39-.046.525.13.12.174.09.336-.12.48-.256.19-.6.41-1.006.654-1.244.743-2.64%201.316-4.185%201.726a17.617%2017.617%200%2001-10.951-.577%2017.88%2017.88%200%2001-5.43-3.35c-.1-.074-.151-.15-.151-.22%200-.047.021-.09.051-.13zm6.565-6.218c0-1.005.247-1.863.743-2.577.495-.71%201.17-1.25%202.04-1.615.796-.335%201.756-.575%202.912-.72.39-.046%201.033-.103%201.92-.174v-.37c0-.93-.105-1.558-.3-1.875-.302-.43-.78-.65-1.44-.65h-.182c-.48.046-.896.196-1.246.46-.35.27-.575.63-.675%201.096-.06.3-.206.465-.435.51l-2.52-.315c-.248-.06-.372-.18-.372-.39%200-.046.007-.09.022-.15.247-1.29.855-2.25%201.82-2.88.976-.616%202.1-.975%203.39-1.05h.54c1.65%200%202.957.434%203.888%201.29.135.15.27.3.405.48.12.165.224.314.283.45.075.134.15.33.195.57.06.254.105.42.135.51.03.104.062.3.076.615.01.313.02.493.02.553v5.28c0%20.376.06.72.165%201.036.105.313.21.54.315.674l.51.674c.09.136.136.256.136.36%200%20.12-.06.226-.18.314-1.2%201.05-1.86%201.62-1.963%201.71-.165.135-.375.15-.63.045a6.062%206.062%200%2001-.526-.496l-.31-.347a9.391%209.391%200%2001-.317-.42l-.3-.435c-.81.886-1.603%201.44-2.4%201.665-.494.15-1.093.227-1.83.227-1.11%200-2.04-.343-2.76-1.034-.72-.69-1.08-1.665-1.08-2.94l-.05-.076zm3.753-.438c0%20.566.14%201.02.425%201.364.285.34.675.512%201.155.512.045%200%20.106-.007.195-.02.09-.016.134-.023.166-.023.614-.16%201.08-.553%201.424-1.178.165-.28.285-.58.36-.91.09-.32.12-.59.135-.8.015-.195.015-.54.015-1.005v-.54c-.84%200-1.484.06-1.92.18-1.275.36-1.92%201.17-1.92%202.43l-.035-.02zm9.162%207.027c.03-.06.075-.11.132-.17.362-.243.714-.41%201.05-.5a8.094%208.094%200%20011.612-.24c.14-.012.28%200%20.41.03.65.06%201.05.168%201.172.33.063.09.099.228.099.39v.15c0%20.51-.149%201.11-.424%201.8-.278.69-.664%201.248-1.156%201.68-.073.06-.14.09-.197.09-.03%200-.06%200-.09-.012-.09-.044-.107-.12-.064-.24.54-1.26.806-2.143.806-2.64%200-.15-.03-.27-.087-.344-.145-.166-.55-.257-1.224-.257-.243%200-.533.016-.87.046-.363.045-.7.09-1%20.135-.09%200-.148-.014-.18-.044-.03-.03-.036-.047-.02-.077%200-.017.006-.03.02-.063v-.06z%22%2F%3E%3C%2Fsvg%3E",
      "ebay": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23E53238%22%20d%3D%22M6.056%2012.132v-4.92h1.2v3.026c.59-.703%201.402-.906%202.202-.906%201.34%200%202.828.904%202.828%202.855%200%20.233-.015.457-.06.668.24-.953%201.274-1.305%202.896-1.344.51-.018%201.095-.018%201.56-.018v-.135c0-.885-.556-1.244-1.53-1.244-.72%200-1.245.3-1.305.81h-1.275c.136-1.29%201.5-1.62%202.686-1.62%201.064%200%201.995.27%202.415%201.02l-.436-.84h1.41l2.055%204.125%202.055-4.126H24l-3.72%207.305h-1.346l1.07-2.04-2.33-4.38c.13.255.2.555.2.93v2.46c0%20.346.01.69.04%201.005H16.8a6.543%206.543%200%2001-.046-.765c-.603.734-1.32.96-2.32.96-1.48%200-2.272-.78-2.272-1.695%200-.15.015-.284.037-.405-.3%201.246-1.36%202.086-2.767%202.086-.87%200-1.694-.315-2.2-.93%200%20.24-.015.494-.04.734h-1.18c.02-.39.04-.855.04-1.245v-1.05h-4.83c.065%201.095.818%201.74%201.853%201.74.718%200%201.355-.3%201.568-.93h1.24c-.24%201.29-1.61%201.725-2.79%201.725C.95%2015.009%200%2013.822%200%2012.232c0-1.754.982-2.91%203.116-2.91%201.688%200%202.93.886%202.94%202.806v.005zm9.137.183c-1.095.034-1.77.233-1.77.95%200%20.465.36.97%201.305.97%201.26%200%201.935-.69%201.935-1.814v-.13c-.45%200-.99.006-1.484.022h.012zm-6.06%201.875c1.11%200%201.876-.806%201.876-2.02s-.768-2.02-1.893-2.02c-1.11%200-1.89.806-1.89%202.02s.765%202.02%201.875%202.02h.03zm-4.35-2.514c-.044-1.125-.854-1.546-1.725-1.546-.944%200-1.694.474-1.815%201.546z%22%2F%3E%3C%2Fsvg%3E",
      "shopee": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23EE4D2D%22%20d%3D%22M15.9414%2017.9633c.229-1.879-.981-3.077-4.1758-4.0969-1.548-.528-2.277-1.22-2.26-2.1719.065-1.056%201.048-1.825%202.352-1.85a5.2898%205.2898%200%200%201%202.8838.89c.116.072.197.06.263-.039.09-.145.315-.494.39-.62.051-.081.061-.187-.068-.281-.185-.1369-.704-.4149-.983-.5319a6.4697%206.4697%200%200%200-2.5118-.514c-1.909.008-3.4129%201.215-3.5389%202.826-.082%201.1629.494%202.1078%201.73%202.8278.262.152%201.6799.716%202.2438.892%201.774.552%202.695%201.5419%202.478%202.6969-.197%201.047-1.299%201.7239-2.818%201.7439-1.2039-.046-2.2878-.537-3.1278-1.19l-.141-.11c-.104-.08-.218-.075-.287.03-.05.077-.376.547-.458.67-.077.108-.035.168.045.234.35.293.817.613%201.134.775a6.7097%206.7097%200%200%200%202.8289.727%204.9048%204.9048%200%200%200%202.0759-.354c1.095-.465%201.8029-1.394%201.9449-2.554zM11.9986%201.4009c-2.068%200-3.7539%201.95-3.8329%204.3899h7.6657c-.08-2.44-1.765-4.3899-3.8328-4.3899zm7.8516%2022.5981-.08.001-15.7843-.002c-1.074-.04-1.863-.91-1.971-1.991l-.01-.195L1.298%206.2858a.459.459%200%200%201%20.45-.494h4.9748C6.8448%202.568%209.1607%200%2011.9996%200c2.8388%200%205.1537%202.5689%205.2757%205.7898h4.9678a.459.459%200%200%201%20.458.483l-.773%2015.5883-.007.131c-.094%201.094-.979%201.9769-2.0709%202.0059z%22%2F%3E%3C%2Fsvg%3E",
      "lazada": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2048%2048%22%20stroke-width%3D%222.4%22%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23F57224%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%20d%3D%22m34.382%206.28l-6.426%203.71c-2.182%201.26-5.732%201.254-7.928-.014L13.56%206.242L4.5%2011.473l19.56%2011.294L43.5%2011.544z%22%2F%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23F57224%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%20d%3D%22M43.5%2011.544v19.27L24.966%2041.517a1.81%201.81%200%200%201-1.81%200L4.5%2030.745V11.473m19.561%2011.294v18.987%22%2F%3E%3C%2Fsvg%3E",
      "etsy": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23F16521%22%20d%3D%22M8.559%202.445c0-.325.033-.52.59-.52h7.465c1.3%200%202.02%201.11%202.54%203.193l.42%201.666h1.27c.23-4.728.43-6.784.43-6.784s-3.196.36-5.09.36H6.635L1.521.196v1.37l1.725.326c1.21.24%201.5.496%201.6%201.606%200%200%20.11%203.27.11%208.64%200%205.385-.09%208.61-.09%208.61%200%20.973-.39%201.333-1.59%201.573l-1.722.33V24l5.13-.165h8.55c1.935%200%206.39.165%206.39.165.105-1.17.75-6.48.855-7.064h-1.2l-1.284%202.91c-1.005%202.28-2.476%202.445-4.11%202.445h-4.906c-1.63%200-2.415-.64-2.415-2.05V12.8s3.62%200%204.79.096c.912.064%201.463.325%201.76%201.598l.39%201.695h1.41l-.09-4.278.192-4.305h-1.391l-.45%201.89c-.283%201.244-.48%201.47-1.754%201.6-1.666.17-4.815.14-4.815.14V2.45h-.05z%22%2F%3E%3C%2Fsvg%3E",
      "aliexpress": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%23FF4747%22%20d%3D%22M5.166%209.096a.022.022%200%200%200-.022.021c0%20.396-.32.717-.713.717a.021.021%200%200%200-.021.022c0%20.012.01.021.021.021.394%200%20.713.322.713.718%200%20.012.01.021.022.021.011%200%20.021-.01.021-.021A.717.717%200%200%201%205.9%209.88a.021.021%200%200%200%200-.043.716.716%200%200%201-.713-.718v-.002a.021.021%200%200%200-.006-.015.022.022%200%200%200-.015-.006zm-3.693.526L0%2013.462h.48l.355-.922h1.782l.354.922h.481L1.98%209.622zm2.264.002v3.838h.491V9.624zm2.375%200v3.838h2.413v-.502H6.613v-1.19H8.19v-.477H6.613v-1.166h1.773v-.502zm-4.386.592l.698%201.82H1.028zm14.689.402a1.466%201.466%200%200%200-.966.366V10.7h-.491v2.763h.49c.002-.477%200-.955.002-1.433a.969.969%200%200%201%20.965-.918zm4.18.007c-.053%200-.105.003-.158.01-.315.031-.606.175-.753.377a.689.689%200%200%200-.14.465c.007.2.066.357.233.496.184.147.42.2.657.259.311.067.426.095.546.186.08.07.133.127.136.27%200%20.25-.221.372-.42.41a.89.89%200%200%201-.894-.344l-.371.288c.33.382.777.505%201.09.5.54-.01.891-.217%201.029-.534.066-.153.063-.309.063-.38a.677.677%200%200%200-.267-.545c-.228-.177-.583-.228-.636-.242-.437-.078-.658-.196-.697-.341-.043-.192.102-.35.297-.411a.76.76%200%200%201%20.857.277l.367-.247a1.166%201.166%200%200%200-.939-.494zm2.387%200c-.052%200-.105.003-.157.01-.316.031-.607.175-.753.377a.689.689%200%200%200-.14.465c.006.2.065.357.233.496.183.147.42.2.657.259.31.067.426.095.545.186.081.07.134.127.136.27.001.25-.221.372-.42.41a.89.89%200%200%201-.894-.344l-.371.288c.33.382.777.505%201.09.5.541-.01.891-.217%201.03-.534.065-.153.062-.309.062-.38a.677.677%200%200%200-.267-.545c-.227-.177-.583-.228-.636-.242-.437-.078-.658-.196-.696-.341-.043-.192.101-.35.297-.411a.76.76%200%200%201%20.857.277l.367-.247a1.167%201.167%200%200%200-.94-.494zm-9.84.002a1.461%201.461%200%200%200-1.42%201.117%201.305%201.305%200%200%200-.041.327v2.833h.491v-1.813c.17.18.487.42.96.454a1.447%201.447%200%200%200%201.208-.627%201.457%201.457%200%200%200-1.199-2.292zm4.804%200a1.448%201.448%200%200%200-1.288%202.08c.255.53.811.87%201.412.833a1.452%201.452%200%200%200%201.012-.51l-.363-.291a.968.968%200%200%201-1.106.273%201.01%201.01%200%200%201-.602-.69h2.239l.002-.427a1.295%201.295%200%200%200-1.306-1.268zm-9.2.08l1.062%201.377-1.062%201.378h.581l.779-1.01.778%201.01h.581l-1.062-1.378%201.062-1.378h-.581l-.778%201.01-.779-1.01zm-3.825.015v2.74h.49v-2.74zm8.233.37a.96.96%200%200%201%20.95.993.963.963%200%200%201-.863.998.962.962%200%200%201-1.034-.739c-.074-.382%200-.746.307-1.019a.959.959%200%200%201%20.64-.233zm4.79.015a.823.823%200%200%201%20.819.755h-1.76a.964.964%200%200%201%20.94-.755z%22%2F%3E%3C%2Fsvg%3E",
      "shopify": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%3E%3Cpath%20fill%3D%22%237AB55C%22%20d%3D%22M15.337%2023.979l7.216-1.561s-2.604-17.613-2.625-17.73c-.018-.116-.114-.192-.211-.192s-1.929-.136-1.929-.136-1.275-1.274-1.439-1.411c-.045-.037-.075-.057-.121-.074l-.914%2021.104h.023zM11.71%2011.305s-.81-.424-1.774-.424c-1.447%200-1.504.906-1.504%201.141%200%201.232%203.24%201.715%203.24%204.629%200%202.295-1.44%203.76-3.406%203.76-2.354%200-3.54-1.465-3.54-1.465l.646-2.086s1.245%201.066%202.28%201.066c.675%200%20.975-.545.975-.932%200-1.619-2.654-1.694-2.654-4.359-.034-2.237%201.571-4.416%204.827-4.416%201.257%200%201.875.361%201.875.361l-.945%202.715-.02.01zM11.17.83c.136%200%20.271.038.405.135-.984.465-2.064%201.639-2.508%203.992-.656.213-1.293.405-1.889.578C7.697%203.75%208.951.84%2011.17.84V.83zm1.235%202.949v.135c-.754.232-1.583.484-2.394.736.466-1.777%201.333-2.645%202.085-2.971.193.501.309%201.176.309%202.1zm.539-2.234c.694.074%201.141.867%201.429%201.755-.349.114-.735.231-1.158.366v-.252c0-.752-.096-1.371-.271-1.871v.002zm2.992%201.289c-.02%200-.06.021-.078.021s-.289.075-.714.21c-.423-1.233-1.176-2.37-2.508-2.37h-.115C12.135.209%2011.669%200%2011.265%200%208.159%200%206.675%203.877%206.21%205.846c-1.194.365-2.063.636-2.16.674-.675.213-.694.232-.772.87-.075.462-1.83%2014.063-1.83%2014.063L15.009%2024l.927-21.166z%22%2F%3E%3C%2Fsvg%3E",
      "google": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20256%20262%22%3E%3Cpath%20fill%3D%22%234285f4%22%20d%3D%22M255.878%20133.451c0-10.734-.871-18.567-2.756-26.69H130.55v48.448h71.947c-1.45%2012.04-9.283%2030.172-26.69%2042.356l-.244%201.622l38.755%2030.023l2.685.268c24.659-22.774%2038.875-56.282%2038.875-96.027%22%2F%3E%3Cpath%20fill%3D%22%2334a853%22%20d%3D%22M130.55%20261.1c35.248%200%2064.839-11.605%2086.453-31.622l-41.196-31.913c-11.024%207.688-25.82%2013.055-45.257%2013.055c-34.523%200-63.824-22.773-74.269-54.25l-1.531.13l-40.298%2031.187l-.527%201.465C35.393%20231.798%2079.49%20261.1%20130.55%20261.1%22%2F%3E%3Cpath%20fill%3D%22%23fbbc05%22%20d%3D%22M56.281%20156.37c-2.756-8.123-4.351-16.827-4.351-25.82c0-8.994%201.595-17.697%204.206-25.82l-.073-1.73L15.26%2071.312l-1.335.635C5.077%2089.644%200%20109.517%200%20130.55s5.077%2040.905%2013.925%2058.602z%22%2F%3E%3Cpath%20fill%3D%22%23eb4335%22%20d%3D%22M130.55%2050.479c24.514%200%2041.05%2010.589%2050.479%2019.438l36.844-35.974C195.245%2012.91%20165.798%200%20130.55%200C79.49%200%2035.393%2029.301%2013.925%2071.947l42.211%2032.783c10.59-31.477%2039.891-54.251%2074.414-54.251%22%2F%3E%3C%2Fsvg%3E",
      "microsoft": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20256%20256%22%3E%3Cpath%20fill%3D%22%23f1511b%22%20d%3D%22M121.666%20121.666H0V0h121.666z%22%2F%3E%3Cpath%20fill%3D%22%2380cc28%22%20d%3D%22M256%20121.666H134.335V0H256z%22%2F%3E%3Cpath%20fill%3D%22%2300adef%22%20d%3D%22M121.663%20256.002H0V134.336h121.663z%22%2F%3E%3Cpath%20fill%3D%22%23fbbc09%22%20d%3D%22M256%20256.002H134.335V134.336H256z%22%2F%3E%3C%2Fsvg%3E",
      "tiktok-shop": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20256%20290%22%3E%3Cpath%20fill%3D%22%23ff004f%22%20d%3D%22M189.72%20104.421c18.678%2013.345%2041.56%2021.197%2066.273%2021.197v-47.53a67%2067%200%200%201-13.918-1.456v37.413c-24.711%200-47.59-7.851-66.272-21.195v96.996c0%2048.523-39.356%2087.855-87.9%2087.855c-18.113%200-34.949-5.473-48.934-14.86c15.962%2016.313%2038.222%2026.432%2062.848%2026.432c48.548%200%2087.905-39.332%2087.905-87.857v-96.995zm17.17-47.952c-9.546-10.423-15.814-23.893-17.17-38.785v-6.113h-13.189c3.32%2018.927%2014.644%2035.097%2030.358%2044.898M69.673%20225.607a40%2040%200%200%201-8.203-24.33c0-22.192%2018.001-40.186%2040.21-40.186a40.3%2040.3%200%200%201%2012.197%201.883v-48.593c-4.61-.631-9.262-.9-13.912-.801v37.822a40.3%2040.3%200%200%200-12.203-1.882c-22.208%200-40.208%2017.992-40.208%2040.187c0%2015.694%208.997%2029.281%2022.119%2035.9%22%2F%3E%3Cpath%20d%3D%22M175.803%2092.849c18.683%2013.344%2041.56%2021.195%2066.272%2021.195V76.631c-13.794-2.937-26.005-10.141-35.186-20.162c-15.715-9.802-27.038-25.972-30.358-44.898h-34.643v189.843c-.079%2022.132-18.049%2040.052-40.21%2040.052c-13.058%200-24.66-6.221-32.007-15.86c-13.12-6.618-22.118-20.206-22.118-35.898c0-22.193%2018-40.187%2040.208-40.187c4.255%200%208.356.662%2012.203%201.882v-37.822c-47.692.985-86.047%2039.933-86.047%2087.834c0%2023.912%209.551%2045.589%2025.053%2061.428c13.985%209.385%2030.82%2014.86%2048.934%2014.86c48.545%200%2087.9-39.335%2087.9-87.857z%22%2F%3E%3Cpath%20fill%3D%22%2300f2ea%22%20d%3D%22M242.075%2076.63V66.516a66.3%2066.3%200%200%201-35.186-10.047a66.47%2066.47%200%200%200%2035.186%2020.163M176.53%2011.57a68%2068%200%200%201-.728-5.457V0h-47.834v189.845c-.076%2022.13-18.046%2040.05-40.208%2040.05a40.06%2040.06%200%200%201-18.09-4.287c7.347%209.637%2018.949%2015.857%2032.007%2015.857c22.16%200%2040.132-17.918%2040.21-40.05V11.571zM99.966%20113.58v-10.769a89%2089%200%200%200-12.061-.818C39.355%20101.993%200%20141.327%200%20189.845c0%2030.419%2015.467%2057.227%2038.971%2072.996c-15.502-15.838-25.053-37.516-25.053-61.427c0-47.9%2038.354-86.848%2086.048-87.833%22%2F%3E%3C%2Fsvg%3E",
      "environment": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%20fill%3D%22none%22%20stroke%3D%22%23687D9B%22%20stroke-width%3D%221.5%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%3E%3Crect%20x%3D%223%22%20y%3D%224%22%20width%3D%2218%22%20height%3D%2216%22%20rx%3D%223%22%2F%3E%3Cpath%20d%3D%22M3%209h18M7%206.5h.01M10%206.5h.01%22%2F%3E%3Ccircle%20cx%3D%2212%22%20cy%3D%2214.5%22%20r%3D%223%22%2F%3E%3Cpath%20d%3D%22M9%2014.5h6M12%2011.5v6%22%2F%3E%3C%2Fsvg%3E",
      "custom": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2024%2024%22%20fill%3D%22none%22%20stroke%3D%22%23687D9B%22%20stroke-width%3D%221.5%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%3E%3Ccircle%20cx%3D%2212%22%20cy%3D%2212%22%20r%3D%229%22%2F%3E%3Cellipse%20cx%3D%2212%22%20cy%3D%2212%22%20rx%3D%224%22%20ry%3D%229%22%2F%3E%3Cpath%20d%3D%22M3%2012h18M5%207h14M5%2017h14%22%2F%3E%3C%2Fsvg%3E"
    };
    // END VENDORED PLATFORM ICONS

    function accountIconKey(account={}) {
      const id=String(account.platform_id||'').toLowerCase();
      if(id!=='custom'&&PLATFORM_ICONS[id])return id;
      const name=String(account.platform||'').toLowerCase().replace(/[\s_-]+/g,'');
      const aliases={facebook:'facebook',instagram:'instagram',tiktok:'tiktok',tiktokshop:'tiktok-shop',twitter:'x',x:'x',youtube:'youtube',linkedin:'linkedin',pinterest:'pinterest',amazon:'amazon',ebay:'ebay',shopee:'shopee',lazada:'lazada',etsy:'etsy',aliexpress:'aliexpress',shopify:'shopify',google:'google',microsoft:'microsoft'};
      if(aliases[name])return aliases[name];
      try {
        const host=new URL(account.url).hostname.toLowerCase();
        const domains={'facebook.com':'facebook','instagram.com':'instagram','tiktok.com':'tiktok','tiktokglobalshop.com':'tiktok-shop','x.com':'x','twitter.com':'x','youtube.com':'youtube','linkedin.com':'linkedin','pinterest.com':'pinterest','amazon.com':'amazon','ebay.com':'ebay','shopee.com':'shopee','lazada.com':'lazada','etsy.com':'etsy','aliexpress.com':'aliexpress','shopify.com':'shopify','google.com':'google','live.com':'microsoft','microsoft.com':'microsoft'};
        for(const [domain,key] of Object.entries(domains))if(host===domain||host.endsWith('.'+domain))return key;
      } catch { /* Custom and legacy accounts can have no website URL. */ }
      return 'custom';
    }
    function iconProps(key,size=18) {
      return {src:PLATFORM_ICONS[key]||PLATFORM_ICONS.custom,alt:'','aria-hidden':true,draggable:false,width:size,height:size,'data-platform-icon':key,
        style:{display:'inline-block',width:size,height:size,objectFit:'contain',flexShrink:0,verticalAlign:'middle',background:key==='environment'?'transparent':'#fff',padding:key==='environment'?0:2,borderRadius:4}};
    }
    const platformIcon=(account,size=18)=>h('img',iconProps(accountIconKey(account),size));
    const environmentIcon=(size=18)=>h('img',iconProps('environment',size));
    function appendIcon(parent,key,size=18) {
      const img=document.createElement('img'),props=iconProps(key,size);
      img.src=props.src;img.alt='';img.setAttribute('aria-hidden','true');img.draggable=false;img.width=img.height=size;img.dataset.platformIcon=key;
      Object.assign(img.style,{...props.style,width:size+'px',height:size+'px',padding:props.style.padding+'px',borderRadius:'4px'});
      parent.append(img);
      return img;
    }
    const CONFIG_FIELDS = ['env_id', 'display_name', 'group', 'tags', 'notes', 'proxy', 'expected_exit_ip',
      'locale', 'accept_languages', 'fingerprint_seed', 'start_url', 'homepage', 'ip_mode'];
    const LABELS = { env_id: '环境编号', display_name: '环境名称', group: '分组', tags: '标签', notes: '备注',
      ip_mode: 'IP 模式', proxy: '代理地址', expected_exit_ip: '预期出口 IP', locale: '区域设置', accept_languages: '请求语言',
      fingerprint_seed: '指纹种子', start_url: '首次启动页面', homepage: '新标签页主页',
      platform: '平台/站点', label: '账号备注', username: '账号名称', password: '更新密码', otp_secret: '更新 OTP 密钥' };
    const emptyAccount = () => ({ platform: '', label: '', username: '', password: '', otp_secret: '' });
    const readJobId = () => { try { return sessionStorage.getItem('lan-env-proxy-job'); } catch { return null; } };
    const rememberJob = job => {
      try { if (job) sessionStorage.setItem('lan-env-proxy-job', job.id); else sessionStorage.removeItem('lan-env-proxy-job'); } catch { /* Storage is optional; the service retains task progress. */ }
    };
    const viewDefaults = { query: '', group: '', tag: '', status: '', sort: 'name' };
    const readView = () => {
      try {
        const value = JSON.parse(sessionStorage.getItem('lan-env-list-view') || '{}');
        const restored = Object.fromEntries(Object.entries(viewDefaults).map(([key, fallback]) =>
          [key, typeof value?.[key] === 'string' ? value[key].slice(0, 300) : fallback]));
        if (!['', 'active', 'account', 'failed', 'untested'].includes(restored.status)) restored.status = '';
        if (!['name', 'updated', 'recent'].includes(restored.sort)) restored.sort = 'name';
        return restored;
      } catch { return { ...viewDefaults }; }
    };
    function parseProxyInput(value) {
      // Split only the address, port and user separators; ':' may be part of a password.
      // Rich text copied from a link can include its Markdown wrapper.
      const text=value.replace(/^[\r\n]+|[\r\n]+$/g,'').replace(/^\[([^\]\r\n]+)\]\(https?:\/\/[^)\r\n]+\)(?=:)/,'$1');
      const match=/^(\[[^\]\s]+\]|[^:\s/@?#]+):([0-9]{1,5})(?::([^:\r\n]*):([^\r\n]*))?$/.exec(text);
      if(!match||Number(match[2])<1||Number(match[2])>65535)return null;
      return {host:match[1].replace(/^\[|\]$/g,''),port:match[2],username:match[3]||'',password:match[4]||''};
    }
    const configOf = row => ({...Object.fromEntries(CONFIG_FIELDS.map(key => [key, row?.[key] || (key==='ip_mode'?'static':'')])),...(row?.proxy_fields?{proxy_fields:{...row.proxy_fields}}:{}),...(row?.proxy_route?{proxy_route:{...row.proxy_route}}:{})});
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const dateLabel = seconds => seconds ? new Date(seconds * 1000).toLocaleString('zh-CN', { hour12: false }) : '—';
    const proxyStatus = env => ['', 'direct', 'system'].includes(env.proxy) ? '无需检测' :
      env.proxy_test?.stale ? '待重新检测' :
      ({ success: '连接正常', failed: '连接失败', mismatch: '出口与预期不符', unsupported: '暂不支持检测', not_required: '无需检测' }[env.proxy_test?.status] || '未检测');
    const CSS = `
      .lan-manager {
        --lm-border:var(--dsw-alias-border-l2,light-dark(#d9dde5,#3c414b));
        --lm-blue:var(--dsw-alias-button-info-fill,#4176e6);
        --lm-accent:var(--dsw-alias-label-brand,light-dark(#225cc9,#96b6ff));
        --lm-muted:var(--dsw-alias-label-secondary,var(--dsw-alias-text-secondary,light-dark(#586174,#afb7c7)));
        --lm-bg:var(--dsw-alias-bg-base,var(--dsw-alias-background-primary,light-dark(#fff,#181b20)));
        --lm-surface:var(--dsw-alias-bg-layer-2,light-dark(#f6f7f9,#22262d));
        --lm-hover:var(--dsw-alias-interactive-bg-hover,light-dark(#2631480f,#fff1));
        --lm-selected:var(--dsw-alias-button-ghost-active-fill,light-dark(#e9effa,#2b3548));
        --lm-danger:var(--dsw-alias-label-danger,light-dark(#b42318,#ff978d));
        --lm-radius:var(--dsw-radius-sm,8px);
        --lm-radius-lg:var(--dsw-radius-md,12px);
        color:var(--dsw-alias-label-primary,inherit); font-size:13px; line-height:1.55; padding:20px; min-width:0; max-width:1040px; box-sizing:border-box; container:lm-panel / inline-size; }
      .lan-manager * { box-sizing:border-box; }
      .lan-manager button,.lan-manager input,.lan-manager select,.lan-manager textarea { font:inherit; color:inherit; }
      .lan-manager button { border:1px solid var(--lm-border); background:transparent; border-radius:var(--lm-radius); padding:7px 11px; cursor:pointer; transition:background .14s, border-color .14s; }
      .lan-manager button:hover:not(:disabled) { background:var(--lm-hover); }
      .lan-manager button:focus-visible,.lan-manager input:focus-visible,.lan-manager select:focus-visible,.lan-manager textarea:focus-visible,.lan-manager summary:focus-visible { outline:2px solid var(--lm-blue); outline-offset:2px; }
      .lan-manager button:disabled { opacity:.55; cursor:wait; }
      .lan-manager .lm-primary { color:#fff; background:var(--lm-blue); border-color:var(--lm-blue); }
      .lan-manager .lm-primary:hover:not(:disabled) { background:var(--dsw-alias-button-info-hover-fill,color-mix(in srgb,var(--lm-blue) 87%,black)); }
      .lan-manager .lm-danger { color:var(--lm-danger); }
      .lan-manager h2 { margin:0; font-size:20px; font-weight:650; } .lan-manager h3 { margin:0 0 12px; font-size:15px; }
      .lan-manager p { margin:6px 0 12px; } .lan-manager small,.lan-manager .lm-muted { color:var(--lm-muted); font-size:13px; }
      .lan-manager .lm-head,.lan-manager .lm-actions { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; }
      .lan-manager .lm-actions { justify-content:flex-start; } .lan-manager .lm-head { margin-bottom:16px; }
      .lan-manager .lm-tabs { display:flex; gap:6px; margin:12px 0 16px; border-bottom:1px solid var(--lm-border); padding-bottom:10px; }
      .lan-manager .lm-tabs button[aria-selected=true] { color:var(--lm-blue); border-color:var(--lm-blue); background:rgba(35,103,223,.06); }
      .lan-manager .lm-filters { display:grid; grid-template-columns:minmax(160px,2fr) repeat(3,minmax(95px,1fr)); gap:10px; margin-bottom:12px; }
      .lan-manager input:not([type=checkbox]),.lan-manager textarea,.lan-manager select { border:1px solid var(--lm-border); border-radius:var(--lm-radius); background:transparent; padding:8px 10px; width:100%; min-width:0; }
      .lan-manager input[aria-invalid=true] { border-color:var(--lm-danger); }
      .lan-manager label.lm-field { display:grid; gap:5px; min-width:0; }
      .lan-manager label.lm-check { display:flex; align-items:center; gap:7px; }
      .lan-manager .lm-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px 18px; }
      .lan-manager .lm-wide { grid-column:1/-1; }
      .lan-manager .lm-section { border-top:1px solid var(--lm-border); padding:18px 0; }
      .lan-manager .lm-section > summary { font-size:15px; font-weight:600; cursor:pointer; margin-bottom:12px; }
      .lan-manager .lm-error { color:var(--lm-danger); font-size:13px; }
      .lan-manager .lm-notice { border:1px solid var(--lm-border); padding:10px 12px; border-radius:var(--lm-radius); margin-bottom:12px; overflow-wrap:anywhere; }
      .lan-manager .lm-list { border-top:1px solid var(--lm-border); }
      .lan-manager .lm-row { display:grid; grid-template-columns:20px minmax(100px,1.6fr) minmax(100px,1fr) auto; gap:12px; align-items:center; border-bottom:1px solid var(--lm-border); padding:14px 0; }
      .lan-manager .lm-row[data-active=true] .lm-name { color:var(--lm-blue); }
      .lan-manager .lm-name { font-weight:600; overflow-wrap:anywhere; } .lan-manager .lm-identity { min-width:0; }
      .lan-manager .lm-identity small { display:block; overflow-wrap:anywhere; }
      .lan-manager .lm-footer { display:flex; justify-content:space-between; gap:10px; flex-wrap:wrap; align-items:center; margin-top:16px; }
      .lan-manager .lm-savebar { position:sticky; bottom:0; background:var(--lm-bg); padding:14px 0 6px; border-top:1px solid var(--lm-border); z-index:2; }
      .lan-manager dl { display:grid; grid-template-columns:120px minmax(0,1fr); gap:6px 14px; margin:12px 0; } .lan-manager dt { color:var(--lm-muted); } .lan-manager dd { margin:0; overflow-wrap:anywhere; }
      .lan-manager .lm-fingerprint-summary { display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center; gap:10px; border:1px solid var(--lm-border); border-radius:var(--lm-radius); padding:10px 12px; margin:12px 0 2px; background:rgba(35,103,223,.045); }
      .lan-manager .lm-fingerprint-summary strong { color:var(--lm-blue); white-space:nowrap; }
      .lan-manager .lm-fingerprint-summary span { min-width:0; overflow-wrap:anywhere; }
      .lan-manager .lm-fingerprint-summary small { text-align:right; white-space:nowrap; }
      .lan-manager .lm-fingerprint-block { padding:14px 0; }
      .lan-manager .lm-fingerprint-block h3 { margin-bottom:8px; }
      .lan-manager .lm-ua-heading { display:flex; flex-wrap:wrap; align-items:center; gap:4px 10px; }
      .lan-manager .lm-ua-heading button { border:0; padding:1px 5px; color:var(--lm-blue); font-size:13px; }
      .lan-manager .lm-ua-detail { display:grid; gap:6px; margin:6px 0; }
      .lan-manager .lm-ua-detail code { display:block; padding:9px 11px; background:var(--lm-hover); border-radius:var(--lm-radius); font-size:12px; line-height:1.55; overflow-wrap:anywhere; user-select:all; }
      .lan-manager .lm-fingerprint-privacy { border-top:1px solid var(--lm-border); padding-top:12px; }
      .lan-manager .lm-progress { width:100%; height:8px; accent-color:var(--lm-blue); }
      .lan-manager .lm-result { border-bottom:1px solid var(--lm-border); padding:9px 0; overflow-wrap:anywhere; }
      .lan-manager .lm-enter { animation:lm-enter .16s ease-out; } @keyframes lm-enter { from { opacity:.86; transform:translateY(2px) } to { opacity:1; transform:none } }
      .lan-manager .lm-just-saved { animation:lm-saved 1.6s ease-out; } @keyframes lm-saved { from { background:rgba(35,103,223,.15) } to { background:transparent } }
      @media(max-width:700px) { .lan-manager { padding:16px; } .lan-manager .lm-filters { grid-template-columns:repeat(2,minmax(0,1fr)); } .lan-manager .lm-row { grid-template-columns:18px minmax(0,1fr) minmax(100px,.65fr) auto; gap:6px; align-items:center; padding:2px 0; min-height:36px; } .lan-manager .lm-status { grid-column:auto; grid-row:auto; min-width:0; overflow:hidden; text-overflow:ellipsis; } .lan-manager .lm-row-actions { grid-column:auto; grid-row:auto; flex-direction:row; gap:4px; } .lan-manager .lm-row-actions button { padding:3px 6px; min-height:26px; font-size:11px; } }
      @media(max-width:440px) { .lan-manager .lm-grid { grid-template-columns:1fr; } .lan-manager dl { grid-template-columns:90px minmax(0,1fr); } }
      @media(max-width:600px) { .lan-manager .lm-fingerprint-summary { grid-template-columns:1fr; gap:4px; } .lan-manager .lm-fingerprint-summary small { text-align:left; } }
      @container lm-panel (max-width:700px) { .lm-filters { grid-template-columns:repeat(2,minmax(0,1fr)) !important; } .lan-manager .lm-row { grid-template-columns:18px minmax(0,1fr) minmax(100px,.65fr) auto !important; gap:6px; align-items:center; padding:2px 0; min-height:36px; } .lan-manager .lm-status { grid-column:auto; grid-row:auto; min-width:0; overflow:hidden; text-overflow:ellipsis; } .lan-manager .lm-row-actions { grid-column:auto; grid-row:auto; flex-direction:row; gap:4px; } .lan-manager .lm-row-actions button { padding:3px 6px; min-height:26px; font-size:11px; } }
      @container lm-panel (max-width:460px) { .lm-grid { grid-template-columns:1fr !important; } .lan-manager dl { grid-template-columns:90px minmax(0,1fr); } }
      @media(prefers-reduced-motion:reduce) { .lan-manager .lm-enter,.lan-manager .lm-just-saved { animation:none; } .lan-manager button { transition:none; } }
    `;

    function useEnvs(doc = document) {
      const [state, setState] = React.useState({ envs: [], active: '', error: '', loading: true, api_version: 0 });
      const inFlight = React.useRef(null);
      const catalog = React.useRef(null);
      const live = React.useRef(true);
      const refresh = React.useCallback(async (fresh = false) => {
        if (fresh === true && inFlight.current) await inFlight.current;
        if (inFlight.current) return inFlight.current;
        inFlight.current = (async () => {
          try {
            const reply = await call(MANAGE + 'list');
            if (!reply.ok) throw new Error(reply.error || '连接失败');
            if (reply.api_version !== 2) throw new Error('管理服务版本不兼容，请升级本地桥接服务');
            if (live.current) {
              const previous=catalog.current;
              const next={...reply,error:'',loading:false};
              for(const key of Object.keys(next)){
                if(previous&&typeof next[key]==='object'&&same(next[key],previous[key]))next[key]=previous[key];
              }
              catalog.current=next;
              setState(old=>{
                const keys=Object.keys(next);
                return keys.length===Object.keys(old).length&&keys.every(key=>old[key]===next[key])?old:next;
              });
              if(!previous||next.envs!==previous.envs||next.environment_layout!==previous.environment_layout)
                environmentCatalogEvents.dispatchEvent(new CustomEvent('updated', { detail: next }));
            }
            return reply;
          } catch (err) {
            if (live.current) setState(old => ({ ...old, loading: false, error: String(err.message || err) }));
            return { ok: false };
          } finally { inFlight.current = null; }
        })();
        return inFlight.current;
      }, []);
      React.useEffect(() => {
        live.current = true;
        let timer, stopped = false, failures = 0, polling = false;
        const poll = async () => {
          clearTimeout(timer);
          if (stopped || doc.hidden || polling) return;
          polling = true;
          const reply = await refresh();
          polling = false;
          failures = reply.ok ? 0 : failures + 1;
          // Runtime indicators have their own shared lightweight status feed.
          // Read the full catalog less often; actions still refresh immediately.
          const delay = reply.ok && reply.live_status === 'connecting' ? 2000 : Math.min(30000, 15000 * (1 + failures));
          if (!stopped && !doc.hidden) timer = setTimeout(poll, delay);
        };
        const onVisibility = () => { clearTimeout(timer); if (!doc.hidden) poll(); };
        const onSidebarOrder=()=>refresh(true);
        environmentCatalogEvents.addEventListener('sidebar-order',onSidebarOrder);
        doc.addEventListener('visibilitychange', onVisibility);
        poll();
        return () => { stopped = true; live.current = false; clearTimeout(timer); doc.removeEventListener('visibilitychange', onVisibility); environmentCatalogEvents.removeEventListener('sidebar-order',onSidebarOrder); };
      }, [refresh,doc]);
      return [state, refresh];
    }

    async function copyLocalCredential(value) {
      const document=workspaceDocument();
      try { await document.defaultView.navigator.clipboard.writeText(value); }
      catch {
        const field=document.createElement('textarea');field.value=value;field.style.cssText='position:fixed;left:-9999px;top:0';document.body.appendChild(field);
        try{field.select();if(!document.execCommand('copy'))throw Error('复制失败，请手动复制');}finally{field.value='';field.remove();}
      }
    }
    function WindowsUserAgent({value}) {
      const [expanded,setExpanded]=React.useState(false);
      const [copyStatus,setCopyStatus]=React.useState('');
      const chrome=/\bChrome\/(\d+)(?:\.\d+)*\s+Safari\/537\.36(?:\s+BlueBean\/\S+)?$/.exec(value);
      // Chrome's Windows UA includes a compatibility token. Preserve the exact
      // reported value and leave unfamiliar/custom agents visible as received.
      if(!chrome||!/\bWindows NT \d/.test(value))return value||'—';
      const copy=async()=>{
        try{await copyLocalCredential(value);setCopyStatus('已复制');}
        catch{setCopyStatus('请选中下方内容复制');}
      };
      return h(React.Fragment,null,
        h('div',{className:'lm-ua-heading'},
          h('span',null,'Chrome '+chrome[1]+' · Windows'),
          h('button',{type:'button','aria-expanded':expanded,onClick:()=>{setExpanded(!expanded);setCopyStatus('');}},
            expanded?'收起完整 UA':'查看完整 UA'),
          expanded&&h('button',{type:'button',onClick:copy},'复制 UA'),
          copyStatus&&h('small',{role:'status'},copyStatus)),
        expanded&&h('div',{className:'lm-ua-detail'},h('code',null,value),
          h('small',null,'Safari/537.36 是 Chrome 标准 UA 中的兼容标记。当前环境使用 Chromium 内核。')));
    }
    function AccountCredentials({account,envId}) {
      const document=workspaceDocument(),window=document.defaultView;
      const [password,setPassword]=React.useState(null),[passwordBusy,setPasswordBusy]=React.useState(false);
      const [otp,setOtp]=React.useState(null),[seconds,setSeconds]=React.useState(0),[message,setMessage]=React.useState('');
      const guard=React.useRef({live:false,generation:0}),passwordTimer=React.useRef(null),otpAction=React.useRef(null);
      const requestAccount=async(action)=>{const r=await call(MANAGE+'accounts',{env_id:envId,account_id:account.account_id,action,...(action==='credential'?{field:'password'}:{})});if(!r.ok)throw Error(r.error||'读取失败，请重试');return r;};
      const hidePassword=()=>{guard.current.generation++;clearTimeout(passwordTimer.current);setPassword(null);setPasswordBusy(false);};
      React.useEffect(()=>{
        let stopped=false,loading=false,deadline=0,failed=false,otpGeneration=0;
        guard.current.live=true;
        const load=async()=>{
          if(stopped||loading||document.hidden||!account.has_otp)return;
          loading=true;const generation=otpGeneration;
          try{const r=await requestAccount('totp');if(stopped||document.hidden||generation!==otpGeneration)return;
            deadline=performance.now()+Math.max(0,r.expires_at-(r.server_time||Date.now()/1000))*1000;
            failed=false;setOtp({code:r.code,deadline});setSeconds(Math.max(0,Math.ceil((deadline-performance.now())/1000)));
          }catch(e){if(!stopped&&generation===otpGeneration){failed=true;setOtp({error:e.message});}}finally{loading=false;}
        };
        otpAction.current=load;
        const tick=()=>{if(document.hidden||stopped)return;const remaining=Math.max(0,Math.ceil((deadline-performance.now())/1000));setSeconds(remaining);if(!remaining&&!failed){setOtp(null);load();}};
        const visibility=()=>{hidePassword();if(document.hidden){otpGeneration++;setOtp(null);deadline=0;}else{failed=false;load();}};
        const blur=()=>hidePassword();
        document.addEventListener('visibilitychange',visibility);window.addEventListener('blur',blur);
        if(account.has_otp)load();
        const timer=account.has_otp?setInterval(tick,1000):null;
        return()=>{stopped=true;guard.current.live=false;guard.current.generation++;clearInterval(timer);clearTimeout(passwordTimer.current);otpAction.current=null;document.removeEventListener('visibilitychange',visibility);window.removeEventListener('blur',blur);};
      },[envId,account.account_id,account.revision,account.has_otp]);
      const reveal=async()=>{
        if(password){hidePassword();return;}if(passwordBusy)return;
        const generation=guard.current.generation;setPasswordBusy(true);setMessage('');
        try{const r=await requestAccount('credential');if(!guard.current.live||generation!==guard.current.generation||document.hidden)return;
          const deadline=performance.now()+Math.min(15000,Math.max(0,(r.expires_at||Date.now()/1000+15)-(r.server_time||Date.now()/1000))*1000);
          setPassword({value:r.value,deadline});passwordTimer.current=setTimeout(hidePassword,Math.max(1,deadline-performance.now()));
        }catch(e){if(guard.current.live&&generation===guard.current.generation)setMessage(e.message);}finally{if(guard.current.live&&generation===guard.current.generation)setPasswordBusy(false);}
      };
      const copy=async(value,label)=>{try{await copyLocalCredential(value);if(guard.current.live)setMessage(label+'已复制');}catch(e){if(guard.current.live)setMessage(e.message);}};
      return h('section',{className:'lm-section lm-credentials','aria-label':'本机账号凭据'},h('h3',null,'本机凭据'),
        h('div',{className:'lm-credential-row'},h('span',null,'密码'),h('code',{className:'lm-password','data-password-value':true},password?.value||(account.has_password?'••••••••':'未保存')),
          account.has_password&&h('div',{className:'lm-actions'},h('button',{type:'button',onClick:reveal,disabled:passwordBusy},password?'隐藏密码':passwordBusy?'读取中…':'查看密码'),h('button',{type:'button',disabled:!password,onClick:()=>{if(password?.deadline>performance.now())copy(password.value,'密码');else hidePassword();}},'复制密码'))),
        h('div',{className:'lm-credential-row'},h('span',null,'2FA'),account.has_otp?h(React.Fragment,null,h('button',{type:'button',className:'lm-otp-code',disabled:!otp?.code||seconds<=0,onClick:()=>{if(otp?.deadline>performance.now()+500)copy(otp.code,'验证码');else otpAction.current?.();}},otp?.code&&seconds>0?otp.code:'······'),h('span',{className:'lm-muted'},otp?.error?'生成失败':seconds>0?seconds+' 秒后更新':'正在更新…'),otp?.error&&h('button',{type:'button',onClick:()=>otpAction.current?.()},'重试')):h('span',{className:'lm-muted'},'未设置')),
        h('p',{className:'lm-muted'},'密码默认隐藏，显示后 15 秒自动隐藏。2FA 自动更新，点击验证码即可复制。'),message&&h('p',{className:'lm-notice',role:'status'},message));
    }

    function AccountFields({value,onChange,platforms,onRemove}) {
      const [search,setSearch]=React.useState('');
      const update=(key,v)=>onChange({...value,[key]:v});
      const p=platforms.find(p=>p.id===value.platform_id);
      const field=(key,label,type='text')=>h('label',{className:'lm-field'},h('span',null,label),h('input',{name:'account.'+key,type,value:value[key]||'',autoComplete:'off',onChange:e=>update(key,e.target.value)}));
      const credential=(key,label)=>h('label',{className:'lm-field'},h('span',null,label),h('div',{className:'lm-inline'},h(WorkspaceSelect,{'aria-label':label+'操作',value:value[key+'_action']||'keep',onChange:e=>update(key+'_action',e.target.value)},h('option',{value:'keep'},value.account_id?'保留原值':'未设置'),h('option',{value:'replace'},'设置 / 替换'),h('option',{value:'clear'},'清除')),h('input',{name:'account.'+key,type:'password',autoComplete:'new-password',value:value[key]||'',placeholder:key==='otp_secret'?'验证器密钥，不是六位验证码':'输入新密码',onChange:e=>onChange({...value,[key]:e.target.value,[key+'_action']:'replace'})})));
      return h('section',{className:'lm-account-edit','data-account-draft':value.client_id||value.account_id},
        h('div',{className:'lm-head'},h('strong',{className:'lm-icon-title'},platformIcon(value,20),value.account_id?'编辑账号':'新增账号',p&&h('span',{className:'lm-muted'},' · '+p.name)),onRemove&&h('button',{type:'button',onClick:onRemove},'移除此条')),
        h('div',{className:'lm-grid'},
          h('label',{className:'lm-field'},h('span',null,'查找平台'),h('input',{type:'search',value:search,placeholder:'Facebook、Amazon 等',onChange:e=>setSearch(e.target.value)})),
          h('label',{className:'lm-field'},h('span',null,'平台 *'),h('div',{className:'lm-platform-control'},platformIcon(value,20),h(WorkspaceSelect,{name:'account.platform_id',value:value.platform_id||'',onChange:e=>{const p=platforms.find(p=>p.id===e.target.value);onChange({...value,platform_id:p?.id||'',platform:p?.name||'',url:p?.url||'',site:''});}},h('option',{value:''},'请选择平台'),...platforms.filter(p=>p.id===value.platform_id||p.name.toLowerCase().includes(search.toLowerCase())).map(p=>h('option',{key:p.id,value:p.id},p.category+' · '+p.name))))),
          !!p?.sites?.length&&h('label',{className:'lm-field'},h('span',null,'国家 / 站点'),h(WorkspaceSelect,{name:'account.site',value:value.site||'',onChange:e=>{const s=p.sites.find(s=>s.name===e.target.value);onChange({...value,site:s?.name||'',url:s?.url||p.url});}},h('option',{value:''},'选择站点'),...p.sites.map(s=>h('option',{key:s.name,value:s.name},s.name)))),
          value.platform_id==='custom'&&field('platform','网站名称'),field('url','网站 / 店铺登录地址 *','url'),field('username','用户名 / 昵称'),field('login','登录账号（邮箱、手机号或 ID）*'),field('label','账号备注'),
          credential('password',value.has_password?'密码（已保存）':'密码'),credential('otp_secret',value.has_otp?'2FA 验证器密钥（已保存）':'2FA 验证器密钥（选填）')),
        value.account_id&&h('label',{className:'lm-check'},h('input',{type:'checkbox',checked:!!value.confirm_identity_change,onChange:e=>update('confirm_identity_change',e.target.checked)}),'更换平台、登录账号或网站域名时，清除旧凭据并启用独立的新会话'),
        value.error&&h('p',{role:'alert',className:'lm-error'},value.error));
    }

    let environmentWindow=null;
    const workspaceDocument=()=>environmentWindow?.doc||document;
    const workspacePosition=enlarged=>console.info('LAN_OVERLAY_UI:'+JSON.stringify({
      action:enlarged?'workspace-enlarge':'workspace-center'
    }));
    function closeEnvironmentWorkspace(){
      const handle=environmentWindow;
      if(!handle)return;
      handle.dispose();
      if(!handle.win.closed)handle.win.close();
    }
    function openEnvironmentWorkspace(create=false){
      const existing=environmentWindow;
      if(existing&&!existing.win.closed){
        workspacePosition(false);
        existing.resetSize?.();
        existing.win.focus();
        if(create){pendingEnvironmentCreate=true;window.dispatchEvent(new Event('lan-env-create'));}
        return true;
      }
      existing?.dispose();
      let win,handle;
      try{
        const {createRoot}=require('react-dom/client');
        if(typeof createRoot!=='function')return false;
        // Keep user activation and the original WindowProxy. The native host
        // recognizes precisely this name and the local DSH main-frame opener.
        win=window.open('about:blank','BlueBeanEnvironmentWorkspace','popup=yes,width=1160,height=760');
        if(!win||win.closed||win===window)return false;
        const doc=win.document;
        doc.title='我的环境 · 蓝豆指纹浏览器';
        doc.documentElement.lang=document.documentElement.lang||'zh-CN';
        const base=doc.createElement('style');
        base.textContent='html,body,#bluebean-environments{width:100%;height:100%;margin:0;overflow:hidden}html{background:var(--dsw-alias-bg-base,light-dark(#fff,#191a1e));color:var(--dsw-alias-label-primary,light-dark(#202127,#ebedf2));font:14px/1.55 system-ui,"Microsoft YaHei UI",sans-serif}body{overscroll-behavior:none}';
        doc.head.appendChild(base);
        const host=doc.createElement('div');
        host.id='bluebean-environments';
        doc.body.replaceChildren(host);
        const syncTheme=()=>{
          if(win.closed)return;
          const source=getComputedStyle(document.querySelector('nav button[aria-label="我的环境"]')||document.body);
          const style=doc.documentElement.style;
          for(const key of ['bg-base','bg-layer-2','background-primary','label-primary','label-secondary','text-secondary','label-danger','label-brand','border-l2','button-info-fill','button-info-hover-fill','button-ghost-active-fill','interactive-bg-hover']){
            const name='--dsw-alias-'+key;
            const value=source.getPropertyValue(name).trim();
            if(value)style.setProperty(name,value);else style.removeProperty(name);
          }
          // Use the resolved DSH palette for the popup, including system and
          // custom themes. Older hosts only exposed their text color.
          const scheme=document.documentElement.style.colorScheme;
          const rgb=source.color.match(/[\d.]+/g)?.map(Number);
          style.colorScheme=document.body.hasAttribute('data-ds-dark-theme')?'dark':
            scheme==='dark'||scheme==='light'?scheme:
            rgb?.length>=3?(rgb[0]*.21+rgb[1]*.72+rgb[2]*.07>150?'dark':'light'):source.colorScheme;
          style.fontFamily='"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", '+(source.fontFamily||'sans-serif');
        };
        syncTheme();
        const root=createRoot(host);
        const themeObserver=new MutationObserver(syncTheme);
        const themeChange=window.matchMedia('(prefers-color-scheme: dark)');
        let watching,disposed=false;
        const dispose=()=>{
          if(disposed)return;
          disposed=true;
          clearInterval(watching);
          themeObserver.disconnect();
          themeChange.removeEventListener('change',syncTheme);
          win.removeEventListener('pagehide',dispose);
          window.removeEventListener('pagehide',closeEnvironmentWorkspace);
          if(environmentWindow===handle){environmentWindow=null;pendingEnvironmentCreate=false;}
          handle.keepDraft?.();
          try{root.unmount();}catch{/* The host may already be gone on browser shutdown. */}
        };
        handle=environmentWindow={win,doc,dispose};
        for(const element of [document.documentElement,document.body]){
          themeObserver.observe(element,{attributes:true,attributeFilter:['class','data-theme','style','data-color-scheme','data-ds-dark-theme','data-ds-theme-source']});
        }
        themeChange.addEventListener('change',syncTheme);
        win.addEventListener('pagehide',dispose,{once:true});
        window.addEventListener('pagehide',closeEnvironmentWorkspace,{once:true});
        // Closing a native widget directly (e.g. Alt+F4) may skip pagehide.
        watching=setInterval(()=>{if(win.closed)dispose();},750);
        pendingEnvironmentCreate=create||pendingEnvironmentCreate;
        root.render(h(LanEnvPanel,{workspace:handle}));
        workspacePosition(false);
        win.focus();
        return true;
      }catch{
        handle?.dispose();
        if(win&&win!==window&&!win.closed)win.close();
        return false;
      }
    }

    // The only native surface is the frameless host. All interactive controls
    // below are rendered by the plugin in the attached document.
    const workspacePaths={
      history:'M3 5v5h5M3.4 10a9 9 0 1 1 1.8 7M12 7v5l3 2',
      desktop:'M3 5h18v12H3zM12 17v4m-4 0h8M7 9l3 3m-3 0V9h3',
      sheet:'M6 3h8l5 5v13H6zM14 3v6h5M9 13h7m-7 4h5',
      layout:'M3 4h18v16H3zM3 9h18m-12 0v11',
      boxes:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM17 14v6m-3-3h6',
      diagnostic:'M5 6h14v13H5zM3 10h2m14 0h2M3 15h2m14 0h2M9 4v2m6-2v2m-6 13v2m6-2v2M8 13h2l2-3 2 5 1-2h1',
      external:'M15 3h6v6m0-6L10 14M10 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-5',
      link:'m9 15 6-6M9 8l2-2a5 5 0 0 1 7 0 5 5 0 0 1 0 7l-2 2m-1 1-2 2a5 5 0 0 1-7-7l2-2',
      plus:'M12 5v14M5 12h14', close:'M6 6l12 12M18 6 6 18', expand:'M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5',
      restore:'M4 9h5V4m6 0v5h5M9 20v-5H4m16 0h-5v5', back:'M19 12H5m6-6-6 6 6 6',
      arrow:'m9 6 6 6-6 6',down:'m6 9 6 6 6-6',check:'m5 12 4 4L19 6',
      grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
      play:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM10 8.7l5 3.3-5 3.3z',
      folder:'M3 7V6a2 2 0 0 1 2-2h5l2.5 3H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
      addFolder:'M3 7V6a2 2 0 0 1 2-2h5l2.5 3H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM9 13h6m-3-3v6',
      inbox:'M3 12l3-7h12l3 7v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM3 12h6c0 4 6 4 6 0h6',
      search:'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0Zm-2 4.7 5.5 5.3',
      filter:'M4 7h5m4 0h7M4 17h9m4 0h3M9 5h4v4H9zM13 15h4v4h-4z',
      refresh:'M20 10a8 8 0 1 0-2 7M20 4v6h-6',
      edit:'m14.8 5.2 4 4M5 15l11-11a2 2 0 0 1 3 0l1 1a2 2 0 0 1 0 3L9 19l-5 1z',
      upload:'M12 15V3M7 8l5-5 5 5M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
      power:'M12 3v9M6.5 5.9a9 9 0 1 0 11 0',
      globe:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM3 12h18m-9-9c-5 5-5 13 0 18 5-5 5-13 0-18Z',
      person:'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM5 20v-1a6 5 0 0 1 6-5h2a6 5 0 0 1 6 5v1',
      settings:'M4 6h16M4 12h16M4 18h16', sort:'M7 4v16m-4-4 4 4 4-4M14 5h6m-6 5h4m-4 5h2',
      grip:'M9 5h.1M15 5h.1M9 12h.1m5.9 0h.1M9 19h.1m5.9 0h.1',
      more:'M5 12h.1m6.9 0h.1m6.9 0h.1',panel:'M3 5h18v14H3zM9 5v14',
    };
    function glyph(name,size=17){
      return h('svg',{width:size,height:size,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor',
        'aria-hidden':true,strokeWidth:name==='more'||name==='grip'?3:1.75,strokeLinecap:'round',strokeLinejoin:'round'},
        h('path',{d:workspacePaths[name]}));
    }
    function WindowHeader({workspace,tabs,tab,onTab,onKeyDown,close,busy}){
      const [enlarged,setEnlarged]=React.useState(false);
      const drag=React.useRef(null),resize=React.useRef(null);
      React.useLayoutEffect(()=>{
        if(workspace)workspace.resetSize=()=>setEnlarged(false);
        return()=>{if(workspace)workspace.resetSize=null;};
      },[workspace]);
      const toggle=()=>{workspacePosition(!enlarged);setEnlarged(!enlarged);};
      const begin=event=>{
        if(!workspace||enlarged||event.button!==0||event.target.closest('button,nav'))return;
        const win=workspace.win;
        drag.current={dx:event.screenX-win.screenX,dy:event.screenY-win.screenY};
        event.currentTarget.setPointerCapture(event.pointerId);
      };
      const move=event=>{
        const offset=drag.current;
        if(!offset||!event.buttons)return;
        workspace.win.moveTo(event.screenX-offset.dx,event.screenY-offset.dy);
      };
      return h('header',{className:'bw-titlebar',onPointerDown:begin,onPointerMove:move,onLostPointerCapture:()=>{drag.current=null;},
        onDoubleClick:e=>{if(workspace&&!e.target.closest('button,nav'))toggle();}},
        h('div',{className:'bw-brand'},environmentIcon(23),h('strong',null,'我的环境')),
        h('nav',{className:'lm-tabs','aria-label':'环境工作区',role:'tablist',onKeyDown},
          ...tabs.map(([key,label])=>h('button',{key,id:'lm-tab-'+key,role:'tab',type:'button',
            'aria-controls':'lm-workspace-content','aria-selected':tab===key,tabIndex:tab===key?0:-1,
            disabled:busy,onClick:()=>onTab(key)},label))),
        workspace&&!enlarged&&h('button',{type:'button',className:'bw-resize','aria-label':'调整窗口大小','data-tip':'拖动或用方向键调整大小',
          onPointerDown:e=>{
            if(e.button!==0)return;
            const win=workspace.win;
            resize.current={dx:win.outerWidth-e.screenX,dy:win.outerHeight-e.screenY};
            e.currentTarget.setPointerCapture(e.pointerId);e.stopPropagation();
          },
          onPointerMove:e=>{
            if(!resize.current||!e.buttons)return;
            e.stopPropagation();
            workspace.win.resizeTo(e.screenX+resize.current.dx,e.screenY+resize.current.dy);
          },
          onLostPointerCapture:()=>{resize.current=null;},
          onKeyDown:e=>{
            const step={ArrowLeft:[-24,0],ArrowRight:[24,0],ArrowUp:[0,-24],ArrowDown:[0,24]}[e.key];
            if(!step)return;
            e.preventDefault();workspace.win.resizeBy(...step);
          }}),
        workspace&&h('div',{className:'bw-window-controls'},
          h('button',{type:'button','aria-label':enlarged?'还原窗口':'放大窗口',onClick:toggle},glyph(enlarged?'restore':'expand',16)),
          h('button',{type:'button','aria-label':'关闭我的环境',disabled:busy,onClick:close},glyph('close',18))));
    }

    function WorkspaceDialog({title,context,onClose,children,footer,locked=false}){
      const ref=React.useRef(null),options=React.useRef({});
      options.current={onClose,locked};
      React.useLayoutEffect(()=>{
        const box=ref.current,doc=box.ownerDocument,previous=doc.activeElement;
        const focusable='button:not([disabled]),input:not([disabled]),textarea:not([disabled]),summary,[tabindex="0"]';
        const cycle=e=>{
          if(doc.querySelector('.bw-pop')||(doc.querySelector('.bw-dialog:has(.bw-confirm-text)')||[...doc.querySelectorAll('.bw-dialog')].at(-1))!==box)return;
          if(e.key==='Escape'){
            e.preventDefault();e.stopPropagation();
            if(!options.current.locked)options.current.onClose();
          }
          if(e.key!=='Tab')return;
          const fields=[...box.querySelectorAll(focusable)].filter(el=>el.getClientRects().length);
          const current=fields.indexOf(doc.activeElement);
          if(current<0||(e.shiftKey?current===0:current===fields.length-1)){
            e.preventDefault();(fields[e.shiftKey?fields.length-1:0]||box).focus();
          }
        };
        doc.addEventListener('keydown',cycle);
        (box.querySelector('[data-autofocus]')||box).focus({preventScroll:true});
        return()=>{doc.removeEventListener('keydown',cycle);if(previous?.isConnected)previous.focus({preventScroll:true});};
      },[]);
      const layer=h('div',{className:'bw-backdrop',onPointerDown:e=>{if(e.target===e.currentTarget&&!locked)onClose();}},
        h('section',{ref,role:'dialog',tabIndex:-1,className:'lm-modal bw-dialog','aria-label':title,'aria-modal':true},
          h('header',{className:'lm-modal-head'},h('div',null,h('h3',null,title),context&&h('small',null,context)),
            h('button',{type:'button',className:'bw-icon','aria-label':'关闭'+title,disabled:locked,onClick:onClose},glyph('close',18))),
          h('div',{className:'lm-modal-body'},children),footer&&h('footer',{className:'lm-modal-foot'},footer)));
      // Dialogs opened inside a scrolling section must cover the window,
      // including its title bar. A container can otherwise clip the backdrop.
      const host=workspaceDocument().querySelector('.lan-manager');
      return host?require('react-dom').createPortal(layer,host):layer;
    }

    // Popovers share the workspace's own root, outside scrolling lists and
    // form sections. Position against the child viewport, including at 150%.
    function useWorkspacePopup(){
      const trigger=React.useRef(null),popup=React.useRef(null),[open,setOpen]=React.useState(false);
      const close=(focus=false)=>{setOpen(false);if(focus)trigger.current?.focus({preventScroll:true});};
      React.useLayoutEffect(()=>{
        if(!open)return;
        const button=trigger.current,box=popup.current,doc=button.ownerDocument,win=doc.defaultView;
        const place=()=>{
          const r=button.getBoundingClientRect(),w=win.innerWidth,h=win.innerHeight;
          const width=Math.min(w-20,Math.max(r.width,box.scrollWidth+2,166));
          box.style.width=width+'px';
          box.style.left=Math.max(10,Math.min(r.left,w-width-10))+'px';
          const above=r.top-14,below=h-r.bottom-14;
          const up=below<Math.min(box.scrollHeight,265)&&above>below;
          box.style.maxHeight=Math.max(64,Math.min(336,up?above:below))+'px';
          box.style.top=up?'auto':(r.bottom+5)+'px';
          box.style.bottom=up?(h-r.top+5)+'px':'auto';
        };
        const outside=e=>{if(!button.contains(e.target)&&!box.contains(e.target))close();};
        const scroll=e=>{if(!box.contains(e.target))close();};
        const key=e=>{
          if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close(true);}
          if(e.key==='Tab'){close(true);return;}
          if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
          if(e.target.tagName==='INPUT'&&['Home','End'].includes(e.key))return;
          const items=[...box.querySelectorAll('button:not([disabled])')];
          if(!items.length)return;
          e.preventDefault();e.stopPropagation();
          const index=items.indexOf(doc.activeElement);
          const next=e.key==='Home'?0:e.key==='End'?items.length-1:e.key==='ArrowDown'?(index+1)%items.length:(index<1?items.length:index)-1;
          items[next].focus();
        };
        place();
        (box.querySelector('input')||box.querySelector('[aria-selected=true]')||box.querySelector('button:not([disabled])'))?.focus();
        doc.addEventListener('pointerdown',outside,true);doc.addEventListener('keydown',key,true);
        doc.addEventListener('scroll',scroll,true);win.addEventListener('resize',place);
        return()=>{doc.removeEventListener('pointerdown',outside,true);doc.removeEventListener('keydown',key,true);
          doc.removeEventListener('scroll',scroll,true);win.removeEventListener('resize',place);};
      },[open]);
      const layer=(content,role,props={})=>open&&require('react-dom').createPortal(
        h('div',{ref:popup,role,className:'bw-pop',...props,onClick:event=>{event.stopPropagation();
          if(event.target.closest('button'))close(true);}},content),
        trigger.current.closest('.lan-manager'));
      return {trigger,open,setOpen,layer};
    }

    function WorkspaceSelect({children,value,onChange,name,disabled=false,'aria-label':label,icon,allowCreate=false}){
      const {trigger,open,setOpen,layer}=useWorkspacePopup();
      const [search,setSearch]=React.useState('');
      const items=React.Children.toArray(children).filter(Boolean).map(el=>el.props);
      const current=items.find(o=>String(o.value)===String(value));
      const term=search.trim().toLowerCase(),filtered=term?items.filter(o=>String(o.children).toLowerCase().includes(term)):items;
      const choose=next=>onChange({target:{value:String(next)}});
      const toggle=()=>{setSearch('');setOpen(!open);};
      return h(React.Fragment,null,
        h('button',{ref:trigger,type:'button',role:'combobox',name,disabled,className:'bw-select',
          'aria-label':label,'aria-expanded':open,'aria-haspopup':'listbox',
          onClick:toggle,onKeyDown:e=>{if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();toggle();}}},
          icon&&glyph(icon,16),h('span',null,current?.children??(value||'请选择')),glyph('down',14)),
        layer(h(React.Fragment,null,
          (items.length>8||allowCreate)&&h('div',{className:'bw-pop-search'},h('input',{type:'search','aria-label':'查找选项',
            placeholder:allowCreate?'搜索或输入新分组':'搜索选项',value:search,maxLength:allowCreate?80:200,
            onChange:e=>setSearch(e.target.value),onKeyDown:e=>{
              if(e.key==='Enter'){e.preventDefault();e.currentTarget.closest('.bw-pop').querySelector('button:not([disabled])')?.click();}
            }})),
          ...filtered.map((o,i)=>h('button',{key:i,type:'button',role:'option','aria-selected':o===current,disabled:o.disabled,
            onClick:()=>choose(o.value)},h('span',null,o.children),o===current&&glyph('check',16))),
          allowCreate&&term&&!items.some(o=>o.value===search.trim()||o.children===search.trim())&&
            h('button',{type:'button',role:'option',onClick:()=>choose(search.trim())},glyph('plus',15),'新建「'+search.trim()+'」'),
          !allowCreate&&!filtered.length&&h('div',{className:'bw-pop-empty'},'无匹配选项')),'listbox',{'aria-label':label}));
    }

    function WorkspaceMenu({label,text,children}){
      const {trigger,open,setOpen,layer}=useWorkspacePopup();
      return h(React.Fragment,null,h('button',{ref:trigger,type:'button',className:text?'bw-menu-label':'bw-icon bw-more',
        'aria-label':label,'aria-expanded':open,'aria-haspopup':'menu','data-tip':label,onClick:()=>setOpen(!open)},
        text||glyph('more',16)),layer(children,'menu',{'aria-label':label}));
    }

    function WorkspaceFile({label,onFile,disabled=false}){
      const [paste,setPaste]=React.useState(null);
      const receive=files=>{if(files?.[0]){setPaste(null);onFile(files[0]);}};
      const drop={onDragOver:e=>{e.preventDefault();e.dataTransfer.dropEffect=disabled?'none':'copy';},
        onDrop:e=>{e.preventDefault();e.stopPropagation();if(!disabled)receive(e.dataTransfer.files);},
        onPaste:e=>{if(e.clipboardData.files.length&&!disabled){e.preventDefault();receive(e.clipboardData.files);}}};
      return h(React.Fragment,null,
        h('button',{...drop,type:'button',disabled,onClick:()=>setPaste(''),className:'bw-file'},glyph('upload',16),label),
        paste!==null&&h(WorkspaceDialog,{title:label,onClose:()=>setPaste(null),
          footer:h('button',{type:'button',className:'lm-primary',disabled:!paste.trim(),onClick:()=>{
            setPaste(null);onFile(new Blob([paste],{type:'text/plain'}));}},'读取内容')},
          h('div',{...drop,className:'bw-drop'},glyph('upload',24),h('strong',null,'将文件拖到这里，或粘贴内容'),
            h('textarea',{value:paste,rows:6,'data-autofocus':true,'aria-label':'文件内容',spellCheck:false,autoComplete:'off',
              placeholder:'按 Ctrl + V 粘贴文件或文本',onChange:e=>setPaste(e.target.value)}))));
    }

    function WorkspaceTooltip({panel}){
      const tip=React.useRef(null);
      React.useEffect(()=>{
        const root=panel.current,win=root.ownerDocument.defaultView,box=tip.current;
        let timer;
        const hide=()=>{clearTimeout(timer);box.hidden=true;};
        const show=e=>{
          hide();
          const item=e.target.closest('[data-tip]');
          if(!item?.dataset.tip||item.disabled)return;
          timer=setTimeout(()=>{
            if(!item.isConnected)return;
            const r=item.getBoundingClientRect();
            box.textContent=item.dataset.tip;box.hidden=false;
            box.style.left=Math.max(8,Math.min(win.innerWidth-box.offsetWidth-8,(r.left+r.right-box.offsetWidth)/2))+'px';
            box.style.top=(r.bottom+box.offsetHeight+14<win.innerHeight?r.bottom+6:r.top-box.offsetHeight-6)+'px';
          },460);
        };
        root.addEventListener('pointerover',show);
        const stop=['pointerout','pointerdown','keydown','scroll'];
        stop.forEach(key=>root.addEventListener(key,hide,true));
        return()=>{hide();root.removeEventListener('pointerover',show);stop.forEach(key=>root.removeEventListener(key,hide,true));};
      },[]);
      return h('div',{ref:tip,role:'tooltip',hidden:true,className:'bw-tip'});
    }

    let pendingEnvironmentCreate=false;
    function openEnvironmentCreator(){
      if(typeof openEnvironmentWorkspace==='function'&&openEnvironmentWorkspace(true))return true;
      const navigation=document.querySelector('nav button[aria-label="我的环境"]');
      if(!navigation)return false;
      pendingEnvironmentCreate=true;
      if(!document.querySelector('.lan-manager'))navigation.click();
      window.dispatchEvent(new Event('lan-env-create'));
      return true;
    }

    function BatchImportPage({hidden,envs,platforms,groupOptions,onChanged,workspaceNotice,connectionWarning}){
      const [kind,setKind]=React.useState('environments'),[method,setMethod]=React.useState('generate');
      const [text,setText]=React.useState(''),[generate,setGenerate]=React.useState({prefix:'',start:1,count:5,group:'',locale:'',start_url:'',proxies:''});
      const [job,setJob]=React.useState(null),[error,setError]=React.useState(''),[busy,setBusy]=React.useState(false);
      const [historyOpen,setHistoryOpen]=React.useState(false),[history,setHistory]=React.useState([]),[filter,setFilter]=React.useState('all'),[search,setSearch]=React.useState('');
      const gate=React.useRef(false),requestId=React.useRef(''),latest=React.useRef(onChanged),inputs=React.useRef({}),jobEpoch=React.useRef(0);
      latest.current=onChanged;
      const running=job&&['running','cancelling'].includes(job.status);
      const response=async p=>{const r=await call(MANAGE+'import',p);if(!r.ok)throw Error(r.error||'导入服务暂不可用');return r;};
      const api=async p=>(await response(p)).job;
      const remember=j=>{jobEpoch.current++;setJob(j);setFilter('all');setSearch('');try{if(j)sessionStorage.setItem('lan-env-import-job',j.id);else sessionStorage.removeItem('lan-env-import-job');}catch{}};
      const run=async fn=>{if(gate.current)return;gate.current=true;setBusy(true);setError('');try{await fn();}catch(e){setError(e.message||'操作失败，请重试');}finally{gate.current=false;setBusy(false);}};
      React.useEffect(()=>{let alive=true;const epoch=jobEpoch.current;let id;try{id=sessionStorage.getItem('lan-env-import-job');}catch{}if(id)api({job_id:id}).then(j=>{if(alive&&j&&epoch===jobEpoch.current){setKind(j.kind);setJob(j);}}).catch(()=>{if(alive&&epoch===jobEpoch.current)setError('上次任务读取失败，可在“任务记录”中找回。');});return()=>{alive=false;};},[]);
      React.useEffect(()=>{if(!running)return;let alive=true,t;const poll=async()=>{try{const j=await api({job_id:job.id});if(!alive)return;setJob(j);setError('');if(['running','cancelling'].includes(j.status))t=setTimeout(poll,600);else latest.current();}catch{if(alive){setError('状态连接暂时断开，正在重连；任务不会重复提交。');t=setTimeout(poll,1800);}}};t=setTimeout(poll,300);return()=>{alive=false;clearTimeout(t);};},[job?.id,running]);
      const button=(label,fn,primary=false,disabled=false)=>h('button',{type:'button',onClick:()=>run(fn),disabled:busy||disabled,className:primary?'lm-primary':''},label);
      const selectKind=next=>run(async()=>{if(job||kind===next)return;jobEpoch.current++;inputs.current[kind]=text;setKind(next);setText(inputs.current[next]||'');requestId.current='';setError('');});
      const showHistory=()=>run(async()=>{const r=await response({action:'history'});setHistory(r.jobs||[]);setHistoryOpen(true);});
      const clearHistory=id=>run(async()=>{await api({action:'discard',job_id:id});setHistory(old=>old.filter(j=>j.id!==id));if(job?.id===id)remember(null);});
      const download=(content,name)=>{const u=URL.createObjectURL(new Blob(['\ufeff'+content],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
      const csv=rows=>rows.map(row=>row.map(v=>'"'+String(v??'').replaceAll('"','""')+'"').join(',')).join('\r\n');
      const headers={environments:['环境名称','分组','代理','首次打开页面','语言'],proxies:['环境','代理'],accounts:['环境','平台','登录账号','密码','2FA密钥','用户名','网站','备注']};
      const first=envs[0]?.env_id||'环境编号';
      const template=()=>download(csv([headers[kind],kind==='environments'?['运营-001','','direct','https://www.google.com/','zh-CN']:kind==='proxies'?[first,'socks5://127.0.0.1:1080']:[first,'facebook','operator@example.com','','','','','']]),'蓝豆-'+({environments:'批量新建',proxies:'代理导入',accounts:'账号导入'}[kind])+'模板.csv');
      const field=(key,label,type='text')=>h('label',{className:'lm-field'},h('span',null,label),
        h('input',{type,name:key,value:generate[key],min:key==='count'?1:key==='start'?0:undefined,
          max:key==='count'?200:key==='start'?999999:undefined,
          placeholder:key==='prefix'?'留空随机生成 8 位名称':undefined,
          disabled:key==='start'&&!generate.prefix.trim(),
          onChange:e=>{requestId.current='';setGenerate({...generate,[key]:type==='number'?Number(e.target.value):e.target.value});}}));
      const preview=()=>run(async()=>{if(!requestId.current)requestId.current=crypto.randomUUID().replaceAll('-','');const id=requestId.current;try{sessionStorage.setItem('lan-env-import-job',id);}catch{}const j=await api({action:'preview',kind,request_id:id,...(kind==='environments'&&method==='generate'?{generate}:{text})});remember(j);});
      const changePlan=()=>run(async()=>{await api({action:'discard',job_id:job.id});remember(null);requestId.current='';});
      const editPreview=async()=>{const source=(await response({action:'source',job_id:job.id})).source;await api({action:'discard',job_id:job.id});remember(null);requestId.current='';setText(source?.text||'');inputs.current[kind]=source?.text||'';if(source?.generate)setGenerate(source.generate);setMethod(source?.method||'csv');if(!source)setError('此旧任务没有保留原始输入，请重新粘贴或上传文件。');};
      const action=name=>run(async()=>{const j=await api({action:name,job_id:job.id});remember(j);if(['apply','retry'].includes(name)){setText('');inputs.current[kind]='';setGenerate(g=>({...g,proxies:''}));}if(j?.status==='complete')latest.current();});
      const stateLabel={preview:'待确认',running:'正在导入',cancelling:'正在停止',cancelled:'已停止',complete:'全部完成',partial:'部分未完成',interrupted:'已中断，可安全继续',unavailable:'记录无法读取'};
      const importStage=!job?0:job.status==='preview'?1:running?2:3;
      const filtered=(job?.rows||[]).filter(r=>(filter==='all'||filter==='errors'&&['failed','invalid'].includes(r.status)||filter==='pending'&&['pending','running'].includes(r.status)||filter==='success'&&r.status==='success')&&[r.label,r.env_id,r.summary,r.error,r.line].join(' ').toLowerCase().includes(search.trim().toLowerCase()));
      return h('section',{hidden,className:'lm-import-page','aria-label':'批量新建与导入'},
        h('nav',{className:'lm-subnav','aria-label':'批量操作类型'},...[['environments','批量新建'],['proxies','代理导入'],['accounts','账号导入']].map(([k,title])=>h('button',{key:k,type:'button','aria-current':!historyOpen&&kind===k?'page':undefined,disabled:busy||!!job||historyOpen,onClick:()=>selectKind(k)},title)),h('button',{type:'button',className:'lm-import-history-toggle',disabled:busy,'aria-current':historyOpen?'page':undefined,onClick:showHistory},'任务记录')),
        !historyOpen&&h('ol',{className:'lm-import-steps','aria-label':'导入步骤'},...['选择内容','检查','执行','查看结果'].map((label,index)=>h('li',{key:label,'aria-current':index===importStage?'step':undefined,'data-complete':index<importStage},label))),
        h('div',{className:'lm-import-feedback',role:'status','aria-live':'polite'},error||workspaceNotice||connectionWarning||'每批最多 200 行，确认前可逐行检查。数据仅保存在本机。'),
        historyOpen&&h('section',{'aria-label':'本机导入任务记录'},h('div',{className:'lm-head'},h('h3',null,'本机任务记录'),button('返回导入',async()=>setHistoryOpen(false))),h('p',{className:'lm-muted'},'可找回其它窗口创建的任务。清除记录只删除本机导入记录，已创建的环境和账号会保留。'),!history.length&&h('p',{className:'lm-empty'},'暂无导入任务'),...history.map(j=>h('article',{key:j.id,className:'lm-import-history-row','data-task-id':j.id},h('div',null,h('strong',null,({environments:'批量新建环境',proxies:'代理导入',accounts:'账号导入'}[j.kind])||'导入记录'),h('small',null,(j.created_at?new Date(j.created_at*1000).toLocaleString():'')+' · '+(stateLabel[j.status]||j.status)+' · '+j.done+'/'+j.total+' 已完成')),h('div',{className:'lm-actions'},j.status!=='unavailable'&&button('查看任务',async()=>{const item=await api({job_id:j.id});inputs.current[kind]=text;setKind(item.kind);setText(inputs.current[item.kind]||'');remember(item);setHistoryOpen(false);}),h('button',{type:'button',disabled:busy||['running','cancelling'].includes(j.status),onClick:()=>clearHistory(j.id)},'清除记录'))))),
        !historyOpen&&!job&&h('fieldset',{disabled:busy,className:'lm-import-form'},
          kind==='environments'&&h('div',{className:'lm-actions lm-section'},...['generate','csv'].map(m=>h('label',{key:m,className:'lm-check'},h('input',{type:'radio',name:'batch-method',checked:method===m,onChange:()=>{setMethod(m);requestId.current='';}}),m==='generate'?'批量生成':'从表格导入'))),
          kind==='environments'&&method==='generate'?h('section',{className:'lm-section'},h('div',{className:'lm-grid'},field('prefix','名称前缀（选填）'),field('start','起始编号','number'),field('count','新建数量（1–200）','number'),h('label',{className:'lm-field'},h('span',null,'分组'),
            h(WorkspaceSelect,{'aria-label':'分组',value:generate.group||'',allowCreate:true,
              onChange:e=>{setGenerate({...generate,group:e.target.value});requestId.current='';}},
              ...groupOptions.map(([key,label])=>h('option',{key,value:key},label)))),field('locale','语言，例如 zh-CN'),field('start_url','首次打开页面')),h('label',{className:'lm-field'},h('span',null,'按顺序分配代理（选填，每行一个）'),h('textarea',{'aria-label':'按顺序分配代理（选填，每行一个）',rows:4,value:generate.proxies,placeholder:'socks5://127.0.0.1:1080\nhttp://127.0.0.1:8080',onChange:e=>{setGenerate({...generate,proxies:e.target.value});requestId.current='';}})),h('p',{className:'lm-muted'},'留空使用直接连接；填写后代理行数须与新建数量相等。每个环境独立生成指纹种子与网站数据分区。')):
          h('section',{className:'lm-section'},h('div',{className:'lm-actions'},button('下载 CSV 模板',async()=>template()),h(WorkspaceFile,{label:'导入 CSV / TSV',disabled:busy,onFile:f=>run(async()=>{if(f.size>1024*1024)throw Error('文件不能超过 1MB');setText(await f.text());requestId.current='';})})),h('label',{className:'lm-field'},h('span',null,'粘贴表格内容（含表头）'),h('textarea',{'aria-label':'粘贴表格内容（含表头）',rows:8,value:text,spellCheck:false,autoComplete:'off',onChange:e=>{setText(e.target.value);requestId.current='';},placeholder:headers[kind].join(',')})),h('p',{className:'lm-muted'},'支持 CSV 或从 Excel 直接复制，含逗号的值用双引号包住。'+({environments:'保留环境名称列，名称留空会随机生成 8 位名称。',proxies:'请填写环境和代理。',accounts:'请填写环境、平台和登录账号。'}[kind])),kind==='accounts'&&h('p',{className:'lm-muted'},'同一环境可填写多行账号。密码等选填；2FA 填验证器密钥，不能填六位验证码。只新增账号，不自动登录网站。')),
          kind!=='accounts'&&h('p',{className:'lm-muted'},'代理格式：http://主机:端口、https://主机:端口、socks5://主机:端口、socks4://主机:端口，或 direct / system。当前内核不支持用户名密码认证代理。'),
          kind!=='environments'&&h('details',{className:'lm-section'},h('summary',null,'查看环境编号'+(kind==='accounts'?'与平台名称':'')),h('p',{className:'lm-muted'},'环境使用准确编号或唯一名称；同名环境请用编号。'),h('div',{className:'lm-import-reference'},...envs.map(e=>h('div',{key:e.env_id},environmentLabel(e)))),kind==='accounts'&&h('p',null,platforms.map(p=>p.name+' ('+p.id+')').join('、'))),
          h('footer',{className:'lm-footer lm-actions'},button('恢复任务',async()=>{let id;try{id=sessionStorage.getItem('lan-env-import-job');}catch{}if(!id)throw Error('没有待恢复的任务');const j=await api({job_id:id});remember(j);if(j)setKind(j.kind);}),h('button',{type:'button',className:'lm-primary',disabled:busy,onClick:preview},busy?'正在检查…':'预览并检查'))),
        !historyOpen&&job&&h(React.Fragment,null,
          h('section',{className:'lm-section'},h('div',{className:'lm-head'},h('h3',null,stateLabel[job.status]||job.status),h('span',null,job.done+' / '+job.total+' 已完成'+(job.failed?' · '+job.failed+' 项失败':'')+(job.invalid?' · '+job.invalid+' 行需修正':''))),h('progress',{max:job.total,value:job.processed??job.done,'aria-label':'导入进度'}),h('p',{className:'lm-muted'},job.status==='preview'?'以下内容尚未写入。请核对后确认导入。':job.status==='complete'?'导入完成。可返回环境列表查看，或开始下一批。':running?'可返回环境列表，任务会继续。停止会保留已完成条目。':'已完成条目会保留。连接或保存故障可重试；配置冲突需检查数据后重新导入。'),
            h('div',{className:'lm-actions'},job.status==='preview'&&button('返回修改',editPreview),job.status==='preview'&&button('确认导入',async()=>{const j=await api({action:'apply',job_id:job.id});remember(j);setText('');inputs.current[kind]='';setGenerate(g=>({...g,proxies:''}));if(j?.status==='complete')latest.current();},true,job.invalid>0),running&&button(job.status==='cancelling'?'正在停止…':'停止后续导入',async()=>remember(await api({action:'cancel',job_id:job.id})),false,job.status==='cancelling'),!running&&job.status!=='preview'&&(job.resumable??job.total-job.done)>0&&h('button',{type:'button',disabled:busy,onClick:()=>action('retry'),className:'lm-primary'},'重试未完成项'),!running&&job.status!=='preview'&&h('button',{type:'button',disabled:busy,onClick:changePlan},'清除任务记录，开始下一批'),job.rows.some(r=>r.error)&&button('下载错误报告',async()=>download(csv([['行号','状态','原因','建议'],...job.rows.filter(r=>r.error).map(r=>[r.line,r.status,r.error,r.retryable===false?'检查后重新导入':'修正后重试'])]),'蓝豆导入错误报告.csv')))),
          h('div',{className:'lm-import-result-tools'},h('input',{type:'search','aria-label':'搜索导入结果',placeholder:'搜索环境、账号或行号',value:search,onChange:e=>setSearch(e.target.value)}),h(WorkspaceSelect,{'aria-label':'筛选导入结果',value:filter,onChange:e=>setFilter(e.target.value)},...Object.entries({all:'全部',errors:'需处理',pending:'待执行',success:'已完成'}).map(([v,t])=>h('option',{key:v,value:v},t))),h('small',{className:'lm-muted','aria-live':'polite'},filtered.length+' / '+job.total+' 条')),
          h('div',{className:'lm-import-rows',role:'list'},!filtered.length&&h('p',{className:'lm-empty'},'没有符合条件的条目'),...filtered.map(r=>h('div',{key:r.line,className:'lm-import-row',role:'listitem','data-status':r.status},h('span',{className:'lm-muted'},r.line),h('div',null,h('strong',null,r.label),h('small',null,r.summary||r.env_id||''),r.error&&h('p',{className:'lm-error'},r.error,r.retryable===false&&h('small',null,'需重新检查数据，直接重试不会覆盖当前配置。'))),h('span',null,({pending:'待执行',running:'保存中',success:'已完成',failed:'失败',invalid:'需修正'}[r.status])||r.status))))));
    }

    function ProxyFields({proxyParts,proxyRoute,nodeLibrary,onChange,busy,errors={},standalone=false}){
      const selectedNode=nodeLibrary?.nodes?.find(node=>node.id===proxyRoute.node_id);
      const nodeLabel=selectedNode?.name||proxyRoute.node_name||'请选择节点';
      const landingScheme=proxyParts.scheme||'http';
      const routeEdit=changes=>onChange({proxy_route:{...proxyRoute,...changes}});
      const proxyChange=(key,value)=>onChange({proxy_fields:{...proxyParts,edited:true,[key]:value,...(key==='password'?{password_action:'replace'}:{}),...(key==='username'&&!value?{password:'',has_password:false,password_action:'clear'}:{})}});
      const splitProxyInput=value=>{const parsed=parseProxyInput(value);if(!parsed)return false;onChange({proxy_fields:{...parsed,scheme:proxyParts.scheme,edited:true,has_password:false,password_action:'replace'}});return true;};
      const proxyField=(key,label)=>h('label',{className:'lm-field'},h('span',null,label),h('input',{name:'proxy.'+key,type:key==='password'?'password':'text',value:proxyParts[key]||'',disabled:!!busy,autoComplete:key==='password'?'new-password':'off',spellCheck:false,inputMode:key==='port'?'numeric':undefined,placeholder:key==='password'&&proxyParts.has_password?'已保存，留空保留':key==='host'?'IP 或 IP:端口:用户:密码':key==='port'?'例如 8080':'选填',onChange:e=>{if(key==='host'&&(e.nativeEvent?.data?.length>1||e.nativeEvent?.inputType==='insertFromPaste'||!e.nativeEvent?.inputType)&&splitProxyInput(e.target.value))return;proxyChange(key,e.target.value);},onPaste:key==='host'?e=>{const text=e.clipboardData.getData('text/plain');if(splitProxyInput(text))e.preventDefault();}:undefined,onBlur:key==='host'?e=>splitProxyInput(e.target.value):undefined,'aria-invalid':!!errors.proxy}));
      return h('div',{className:'lm-network-fields'},
          h('label',{className:'lm-check'},h('input',{type:'checkbox',checked:proxyRoute.transit,onChange:e=>routeEdit({transit:e.target.checked})}),'启用中转节点'),
          proxyRoute.transit&&h('label',{className:'lm-field'},h('span',null,'中转节点'),h(WorkspaceSelect,{'aria-label':'中转节点',value:proxyRoute.node_id,onChange:e=>routeEdit({node_id:e.target.value,node_name:''})},
            h('option',{value:''},'选择节点'),
            proxyRoute.node_id&&!selectedNode&&h('option',{value:proxyRoute.node_id},nodeLabel+(nodeLibrary?'（已失效）':'')),
            ...((nodeLibrary?.nodes||[]).map(node=>h('option',{key:node.id,value:node.id},node.name+' · '+node.protocol.toUpperCase()+' · '+(nodeLibrary.sources.find(source=>source.id===node.source_id)?.name||'')))))),
          h('label',{className:'lm-check'},h('input',{type:'checkbox',checked:proxyRoute.landing,onChange:e=>routeEdit({landing:e.target.checked})}),'启用落地代理'),
          proxyRoute.landing&&h('div',{className:'lm-grid'},
            h('label',{className:'lm-field'},h('span',null,'落地协议'),h(WorkspaceSelect,{'aria-label':'落地协议',value:landingScheme,onChange:e=>proxyChange('scheme',e.target.value)},
              ...[['http','HTTP'],['https','HTTPS'],['socks5','SOCKS5'],...(landingScheme==='socks4'?[['socks4','SOCKS4（旧配置）']]:[])].map(([value,label])=>h('option',{key:value,value},label)))),
            proxyField('host','IP / 主机名'),proxyField('port','端口'),proxyField('username','用户'),proxyField('password','密码')),
          !standalone&&!proxyRoute.transit&&!proxyRoute.landing&&h('label',{className:'lm-field'},h('span',null,'连接方式'),
            h(WorkspaceSelect,{value:proxyRoute.unproxied||'direct',onChange:e=>routeEdit({unproxied:e.target.value})},h('option',{value:'direct'},'直接连接'),h('option',{value:'system'},'跟随系统'))),
          errors.proxy&&h('small',{role:'alert',className:'lm-error'},errors.proxy));
    }

    const resourceLabel=kind=>kind==='account'?'账号':'代理';
    const resourceTitle=(kind,row)=>kind==='account'?row.login:row.name;
    const resourceRef=({library_id,revision,usage_token})=>({library_id,revision,usage_token});
    const resourceUse=(kind,row)=>kind==='account'?[row.platform,row.site,row.username].filter(Boolean).join(' · '):
      [row.node_name,row.proxy_fields?.scheme?.toUpperCase(),row.address!==row.name&&row.address].filter(Boolean).join(' · ');
    function ResourceName({kind,row}){
      const name=resourceTitle(kind,row);
      return h('div',{className:'bl-name'},
        h('span',{className:'bl-icon'},kind==='account'?platformIcon(row,21):glyph('globe',21)),
        h('div',null,h('strong',{title:name},name),h('small',null,resourceUse(kind,row)||'—')));
    }

    function BindingLabels({bindings}){
      return h('div',{className:'bl-binding-list'},
        ...bindings.map(b=>h('div',{key:b.env_id},h('span',null,b.display_name),b.display_name!==b.env_id&&h('small',null,b.env_id))));
    }

    function ResourceTable({kind,rows,onPick,onEdit,onManage,onDelete,onTest,onAdd,selected=[],busy,testing}){
      const [query,setQuery]=React.useState(''),[filter,setFilter]=React.useState('all'),[page,setPage]=React.useState(0);
      const isAccount=kind==='account',label=resourceLabel(kind),picking=!!onPick;
      const available=rows.filter(r=>!r.bindings.length).length,needle=query.trim().toLowerCase();
      const filtered=rows.filter(r=>(filter==='all'||(filter==='free')===!r.bindings.length)&&
        (!needle||[resourceTitle(kind,r),resourceUse(kind,r),r.label,r.url,r.address,r.proxy_fields?.username,
          ...r.bindings.flatMap(b=>[b.display_name,b.env_id])].some(v=>v?.toLowerCase().includes(needle))));
      const size=picking?12:30,total=Math.ceil(filtered.length/size),index=Math.min(page,Math.max(0,total-1));
      const visible=filtered.slice(index*size,(index+1)*size);
      const scopes=[['all','全部',rows.length],['free','未绑定',available],['bound','已绑定',rows.length-available]];
      const status=row=>{
        const count=row.bindings.length,first=row.bindings[0];
        const preview=count===1?environmentLabel(first):
          row.bindings.slice(0,2).map(b=>b.display_name).join('、')+(count>2?' 等':'');
        return h('div',{className:'bl-assignment','data-bound':count>0},
          h('span',null,h('i'),count?'已绑定 '+count+' 个环境':'未绑定'),
          count>0&&h('small',null,preview)
        );
      };
      return h('section',{className:'bl-table','data-library':kind,'data-picker':picking},
        h('div',{className:'bl-tools'},
          h('div',{className:'bl-search'},glyph('search',16),h('input',{type:'search',value:query,autoComplete:'off',
            'aria-label':'搜索'+label,'data-autofocus':picking||undefined,
            placeholder:isAccount?'搜索账号、平台、备注或环境':'搜索代理、地址、用户或环境',
            onChange:e=>{setQuery(e.target.value);setPage(0);}}),
            query&&h('button',{type:'button',className:'bw-icon','aria-label':'清空'+label+'搜索',
              onClick:e=>{e.currentTarget.previousElementSibling.focus();setQuery('');setPage(0);}},glyph('close',15))),
          h('div',{className:'bl-filters',role:'group','aria-label':'绑定状态'},...scopes.map(([v,title,count])=>
            h('button',{type:'button',key:v,'aria-pressed':v===filter,onClick:()=>{setFilter(v);setPage(0);}},title,h('span',null,count))))),
        !rows.length?h('div',{className:'bw-empty bl-empty'},h('span',null,glyph(isAccount?'person':'globe',28)),
          h('h3',null,'还没有'+label),
          h('p',null,picking?'可以返回环境编辑页直接添加，保存后自动进入'+label+'库。':
            isAccount?'先保存平台账号，稍后再选择使用它的环境。':'保存代理地址和认证信息后，即可在不同环境选择这条线路。'),
          !picking&&h('button',{type:'button',className:'lm-primary',onClick:onAdd,disabled:busy},'添加'+label)):
        !filtered.length?h('div',{className:'bw-empty bl-empty'},h('h3',null,'没有符合条件的'+label),
          h('button',{type:'button',onClick:()=>{setFilter('all');setQuery('');setPage(0);}},'清空筛选')):
        h('div',{className:'bl-list',role:'list','aria-label':label+'列表'},
          h('div',{className:'bl-row bl-columns','aria-hidden':true},h('span',null,isAccount?'登录账号 / 平台':'代理名称 / 线路'),
            h('span',{className:'bl-details'},isAccount?'登录资料':'认证信息'),h('span',null,'绑定环境'),h('span',null,'操作')),
          ...visible.map(row=>{
            const id=row.library_id,name=resourceTitle(kind,row),chosen=selected.includes(id);
            const result=testing?.[id],credential=isAccount?[row.has_password&&'密码',row.has_otp&&'2FA'].filter(Boolean).join(' · '):
              row.proxy_fields?.username||(!row.proxy_route?.landing?'仅中转':'无需认证');
            return h('article',{key:id,role:'listitem',className:'bl-row','data-resource':id},
              h(ResourceName,{kind,row}),
              h('div',{className:'bl-details'},
                h('span',null,credential||'未保存凭据'),
                isAccount&&h('small',null,row.label||row.url||'—'),
                !isAccount&&h('small',{'data-ok':result?.ok},result?(result.ok?(result.exit_ip||'已连接')+' · '+(result.latency_ms??'—')+' ms':result.error||'检测失败'):
                  row.proxy_route?.transit&&!row.proxy_route?.node_available?'中转节点不可用':row.proxy_fields?.has_password?'已保存密码':'尚未检测')),
              picking?status(row):h('button',{type:'button',className:'bl-bindings','aria-label':'查看绑定环境 · '+name,
                onClick:()=>onManage(row),disabled:busy},status(row)),
              h('div',{className:'bl-actions'},picking?
                h('button',{type:'button',className:!chosen?'bl-select':'',disabled:busy||chosen,onClick:()=>onPick(row)},chosen?'已选择':'选择'):
                h(React.Fragment,null,
                  !isAccount&&h('button',{type:'button',onClick:()=>onTest(row),disabled:busy},'检测'),
                  h('button',{type:'button',onClick:()=>onManage(row),disabled:busy},row.bindings.length?'管理绑定':'绑定环境'),
                  h('button',{type:'button',onClick:()=>onEdit(row),disabled:busy},'编辑'),
                  h(WorkspaceMenu,{label:'更多操作 · '+name},
                    h('button',{type:'button',onClick:()=>onDelete(row),disabled:busy},'删除'+label)))));
          })),
        total>1&&h('div',{className:'bl-page'},
          h('button',{type:'button',disabled:index===0,onClick:()=>setPage(index-1)},'上一页'),
          h('span',null,(index+1)+' / '+total),
          h('button',{type:'button',disabled:index+1>=total,onClick:()=>setPage(index+1)},'下一页')));
    }

    function BindingDialog({kind,row,environments,busy,onClose,onVisit,onBind,onUnbind,notice}){
      const [query,setQuery]=React.useState('');
      const assigned=new Set(row.bindings.map(b=>b.env_id));
      const needle=query.trim().toLowerCase();
      const options=environments.filter(e=>!assigned.has(e.env_id)&&[e.display_name,e.env_id,e.group].some(x=>x?.toLowerCase().includes(needle)));
      const [limit,setLimit]=React.useState(30);
      return h(WorkspaceDialog,{title:'管理绑定',locked:busy,onClose,
        context:kind==='account'?'不同环境各自保留网站登录会话。':'一个环境同时使用一条代理线路。'},
        h('div',{className:'bl-bind-dialog'},h(ResourceName,{kind,row}),
          notice&&h('p',{className:'lm-notice',role:'status'},notice),
          h('h4',null,'已绑定环境 · '+assigned.size),
          assigned.size?row.bindings.map(b=>h('div',{key:b.env_id,className:'bl-option'},
            h('div',null,h('strong',null,b.display_name),b.display_name!==b.env_id&&h('small',null,b.env_id)),
            h('button',{type:'button',disabled:busy,onClick:()=>onVisit(b.env_id)},'查看环境'),
            h('button',{type:'button',disabled:busy,onClick:()=>onUnbind(b)},'解绑'))):
            h('p',{className:'lm-muted'},'当前未绑定任何环境'),
          h('h4',null,'绑定到其他环境'),
          !environments.length?h('p',{className:'lm-muted'},'还没有环境，创建环境时可直接从库中选择。'):
          h(React.Fragment,null,h('label',{className:'bl-search'},glyph('search',16),
            h('input',{type:'search',value:query,'aria-label':'搜索可绑定环境',placeholder:'搜索环境名称、编号或分组',
              onChange:e=>{setQuery(e.target.value);setLimit(30);}})),
            !options.length&&h('p',{className:'lm-muted'},'没有可选环境'),
            ...options.slice(0,limit).map(e=>h('div',{key:e.env_id,className:'bl-option'},
              h('div',null,h('strong',null,e.display_name),h('small',null,(e.display_name===e.env_id?'':e.env_id+' · ')+(e.group||'未分组'))),
              h('button',{type:'button',className:'bl-select',disabled:busy,onClick:()=>onBind(e)},'绑定'))),
            options.length>limit&&h('button',{type:'button',onClick:()=>setLimit(n=>n+30)},'显示更多'))));
    }

    const addonKinds={skill:'Skill',mcp:'MCP',browser:'浏览器插件'};
    const addonSources={bundled:'DSH 内置',provider:'插件提供',local:'本机安装',configured:'DSH 配置',unpacked:'已解压',
      store:'应用商店',installed:'已安装',policy:'策略管理'};
    const addonStates={enabled:'已启用',disabled:'已停用',terminated:'已停止',blocked:'已阻止',connected:'已连接',
      connecting:'连接中',reconnecting:'重连中',failed:'连接失败',closed:'连接关闭','waiting-credentials':'等待凭据',
      'waiting-authorization':'等待授权',unavailable:'未连接'};
    const addonIssues=['failed','closed','unavailable','blocked','terminated','waiting-credentials','waiting-authorization'];
    const addonActions={restore:'恢复',enable:'启用',disable:'停用',uninstall:'卸载',restart:'重连',probe:'测试连接',scope:'保存应用环境',
      links:'保存关联',developer:'修改开发者模式',install:'安装'};
    const addonIcons=new Map();
    let iconQueue=Promise.resolve();
    async function addonRequest(payload,signal){
      const writing=payload.op==='commit';
      let response,body;
      try{
        response=await window.fetch(new URL('/bluebean/addons',window.location.origin),{
          method:'POST',credentials:'same-origin',cache:'no-store',redirect:'error',
          headers:{'Content-Type':'application/json','X-BlueBean-Addons':'1'},
          body:JSON.stringify(payload),signal:AbortSignal.any([AbortSignal.timeout(writing?90000:payload.op==='prepare'?62000:18000),...(signal?[signal]:[])])});
        body=await response.json();
      }catch{
        throw new Error(writing?'未收到完整回执，请先刷新核对结果。':'暂时无法连接插件服务，请重新连接 DSH 后刷新。');
      }
      if(!response.ok||!body.ok)throw new Error(body.error||'插件服务暂时不可用，请刷新后重试。');
      return body;
    }
    // Keep provider metadata intact in Details. Localize the short card text
    // only for known DSH-supplied entries, never a user Skill with the same name.
    function addonDisplay(row){
      if(row.kind!=='skill'||row.source==='local')return null;
      if(row.name==='computer-use')return ['desktop','在桌面应用中查看界面、操作控件并完成交互。'];
      if(row.name.startsWith('diagnose-windows-'))return ['diagnostic','协助排查 Windows 环境下的 DSH 运行异常。'];
      if(row.name==='office')return ['sheet','创建、读取和编辑文档、电子表格及演示文稿。'];
      if(row.name==='official-plugins')return ['boxes','查找 DSH 官方插件，了解功能和适用场景。'];
      if(row.name==='personalized-pages')return ['layout','根据需求创建个性化页面和交互式小工具。'];
      return null;
    }
    function AddonAvatar({row}){
      const box=React.useRef(null);
      const key=row.id+'@'+row.updated;
      const [image,setImage]=React.useState(()=>addonIcons.get(key));
      React.useEffect(()=>{
        if(!row.has_icon)return;
        const node=box.current,win=node.ownerDocument.defaultView;
        let active=true;
        const load=()=>{
          iconQueue=iconQueue.then(async()=>{
            if(!active)return;
            let icon=addonIcons.get(key);
            if(!icon){
              const res=await addonRequest({op:'icon',id:row.id,updated:row.updated});
              if(!active||!res.icon)return;
              icon=res.icon;
              if(addonIcons.size>=160)addonIcons.delete(addonIcons.keys().next().value);
              addonIcons.set(key,icon);
            }
            if(active)setImage(icon);
          }).catch(()=>{});
        };
        const observer=new win.IntersectionObserver(entries=>{
          if(entries.some(e=>e.isIntersecting)){observer.disconnect();load();}
        },{rootMargin:'120px'});
        observer.observe(node);
        return()=>{active=false;observer.disconnect();};
      },[key,row.has_icon]);
      const initials=Array.from(row.name.replace(/^dsh[-_]/i,'').trim())[0]?.toUpperCase();
      const icon=addonDisplay(row)?.[0];
      return h('span',{className:'ba-avatar',ref:box,'data-kind':row.kind,'data-symbol':icon,'aria-hidden':true},
        image?h('img',{src:image,alt:'',draggable:false,onError:()=>setImage('')}):icon?glyph(icon,23):initials||glyph('grid',20));
    }
    function AddonPage({doc}){
      const [data,setData]=React.useState(null),[error,setError]=React.useState(''),[note,setNote]=React.useState('');
      const [kind,setKind]=React.useState('all'),[status,setStatus]=React.useState('all'),[query,setQuery]=React.useState('');
      const [pending,setPending]=React.useState(''),[modal,setModal]=React.useState(null),[problem,setProblem]=React.useState('');
      const gate=React.useRef(false),view=React.useRef(null),search=React.useRef(null),alive=React.useRef(false);
      const current=React.useRef(''),read=React.useRef(null),modalRef=React.useRef(null);
      modalRef.current=modal;
      const refresh=React.useCallback(async(quick=false)=>{
        if(quick&&(read.current||gate.current||doc.hidden||modalRef.current))return;
        read.current?.abort();
        const request=new AbortController();
        read.current=request;
        try{
          const value=await addonRequest({op:'list',quick,previous:current.current},request.signal);
          if(!alive.current||request!==read.current)return;
          if(!value.unchanged){current.current=value.revision;setData(value);}
          setError('');
        }catch(e){
          if(alive.current&&read.current===request&&!request.signal.aborted)setError(e.message);
        }finally{if(read.current===request)read.current=null;}
      },[doc]);
      React.useEffect(()=>{
        alive.current=true;
        const win=doc.defaultView;
        const wake=()=>{if(!doc.hidden&&!gate.current&&!modalRef.current)refresh(false);};
        const timer=win.setInterval(()=>refresh(true),1600);
        const key=e=>{
          if(modalRef.current||doc.querySelector('.bw-pop')||e.isComposing)return;
          if((e.ctrlKey||e.metaKey)&&['f','k'].includes(e.key.toLowerCase())){
            e.preventDefault();search.current?.select();
          }
          if(e.key==='Escape'&&(gate.current||search.current?.value)){
            e.preventDefault();e.stopPropagation();if(!gate.current)setQuery('');
          }
        };
        win.addEventListener('focus',wake);doc.addEventListener('visibilitychange',wake);doc.addEventListener('keydown',key,true);
        refresh();
        return()=>{
          alive.current=false;read.current?.abort();win.clearInterval(timer);
          win.removeEventListener('focus',wake);doc.removeEventListener('visibilitychange',wake);doc.removeEventListener('keydown',key,true);
        };
      },[doc,refresh]);
      React.useEffect(()=>{
        if(!note)return;
        const timer=setTimeout(()=>setNote(''),4400);return()=>clearTimeout(timer);
      },[note]);
      React.useLayoutEffect(()=>{view.current?.scrollTo(0,0);},[kind,status,query]);
      const items=data?.items||[],envs=data?.envs||[],busy=!!pending;
      const byKey=new Map(items.map(row=>[row.key,row]));
      const matches=(text,q)=>text.toLocaleLowerCase().includes(q.trim().toLocaleLowerCase());
      const available=items.filter(row=>(kind==='all'||row.kind===kind)&&
        (status==='all'||status==='enabled'&&row.enabled||status==='disabled'&&!row.enabled||
          status==='linked'&&row.related.length||status==='issue'&&addonIssues.includes(row.status))&&
        matches([row.name,row.id,row.description,addonDisplay(row)?.[1],row.version,addonKinds[row.kind],addonSources[row.source]].join(' '),query))
        .sort((a,b)=>Number(!a.can_uninstall)-Number(!b.can_uninstall)||a.name.localeCompare(b.name,'zh-CN',{numeric:true}));
      const show=next=>{setProblem('');setNote('');setModal(next);};
      const update=patch=>{setProblem('');setModal(value=>({...value,...patch}));};
      const close=()=>{
        if(gate.current)return;
        if(modal?.plan)addonRequest({op:'cancel',ticket:modal.plan.ticket}).catch(()=>{});
        show(null);refresh(false);
      };
      const run=async(label,job)=>{
        if(gate.current)return;
        gate.current=true;setPending(label);setProblem('');setNote('');
        read.current?.abort();read.current=null;
        try{await job();}
        catch(e){
          if(alive.current){
            if(modalRef.current&&!modalRef.current.plan)setProblem(e.message);
            else{setModal(null);setNote('');setProblem(e.message);}
          }
        }finally{gate.current=false;if(alive.current)setPending('');}
      };
      const submit=async(plan,selected=[])=>{
        try{
          const reply=await addonRequest({op:'commit',ticket:plan.ticket,selected});
          show(null);
          if(plan.action==='install'||plan.action==='restore'){
            if(kind!=='all'&&kind!==plan.kind)setKind(plan.kind);
            setStatus('all');setQuery('');
          }
          setNote(reply.message||(plan.action==='uninstall'?'已卸载 '+reply.removed+' 项':plan.action==='developer'?
            '开发者模式已'+(plan.enabled?'开启':'关闭'):addonActions[plan.action]+'成功'));
        }catch(e){
          setModal(null);setProblem(e.message);
        }finally{await refresh(false);}
      };
      const change=(action,row,extra={},confirm=false)=>run(confirm?'正在核对':'正在'+addonActions[action],async()=>{
        const plan=await addonRequest({op:'prepare',action,key:row?.key,revision:row?.revision,...extra});
        if(confirm)show({type:'confirm',plan,selection:[],path:extra.path||''});
        else await submit(plan);
      });
      const native=(action,id)=>run('正在打开',async()=>{
        await addonRequest({op:'open',action,id});
        show(null);setNote('已在浏览器中打开');
      });
      const details=row=>show({type:'details',row});
      const scope=row=>show({type:'scope',row,all:row.env_ids===null,selection:[...(row.env_ids||[])],text:''});
      const link=row=>show({type:'links',row,text:'',selection:row.related.filter(v=>v.reasons.includes('手动关联')).map(v=>v.key)});
      const install=()=>show({type:'install',kind:kind==='all'?'skill':kind,path:'',name:'',url:''});
      const button=(label,onClick,disabled=false,cls='',properties={})=>h('button',{type:'button',className:cls,
        disabled:busy||disabled,onClick,...properties},label);
      const icon=(name,label,action,disabled=false)=>button(glyph(name,17),action,disabled,'bw-icon',{'aria-label':label,'data-tip':label});
      const statusTag=row=>h('span',{className:'ba-status','data-tone':addonIssues.includes(row.status)?'issue':
        !row.enabled?'off':row.status==='connected'||row.status==='enabled'?'ok':'wait'},addonStates[row.status]||'待确认');
      const scopeLabel=row=>row.env_ids===null?'全部环境':row.env_ids?.length===1?
        envs.find(e=>e.id===row.env_ids[0])?.name||'环境已移除':(row.env_ids?.length||0)+' 个环境';
      const avatar=row=>h(AddonAvatar,{key:row.key+(row.updated||''),row});
      const version=row=>row.version?'v'+row.version.replace(/^v(?=[0-9])/i,''):'版本未标注';
      const card=row=>h('article',{key:row.key,className:'ba-card','data-addon':row.key,'data-kind':row.kind,'aria-label':row.name},
        h('div',{className:'ba-top'},avatar(row),
          h('div',{className:'ba-title'},button(row.name,()=>details(row),false,'ba-name',{'data-tip':row.name}),
            h('div',{className:'ba-meta'},h('span',null,addonKinds[row.kind]),h('span',{'data-tip':version(row)},version(row)),statusTag(row)))),
        h('p',{className:'ba-description'},addonDisplay(row)?.[1]||row.description||'暂无简介'),
        h('div',{className:'ba-info'},
          row.kind==='browser'?button(h(React.Fragment,null,glyph('globe',14),h('span',null,scopeLabel(row))),
            ()=>scope(row),!row.can_scope,'ba-text',{'aria-label':'应用环境','data-tip':'应用环境 · '+scopeLabel(row)}):
          h('span',{className:'ba-source'},addonSources[row.source]||'DSH'),
          !!row.related.length&&button(h(React.Fragment,null,glyph('link',14),'关联 '+row.related.length),()=>link(row),false,'ba-text ba-linked'),
          button(h(React.Fragment,null,'详情',glyph('arrow',13)),()=>details(row),false,'ba-text ba-detail')),
        h('div',{className:'ba-buttons'},...['enable','disable','uninstall'].map(action=>
          button(addonActions[action],()=>change(action,row,{},action==='uninstall'||action==='enable'&&row.kind==='mcp'),
            !row['can_'+action],'ba-'+action,{key:action,'data-action':action,
              'data-tip':!row['can_'+action]&&row.reason?row.reason:undefined}))));

      const message=(text,tone='')=>h('div',{className:'ba-message','data-tone':tone,role:tone==='warn'?'alert':'status'},text);
      const dialog=(title,context,content,action,cancel=close)=>h(WorkspaceDialog,{key:modal.type,title,context,onClose:cancel,locked:busy,
        footer:h('div',{className:'lm-actions'},busy&&h('small',{role:'status'},pending+'…'),
          button(action?'取消':'完成',cancel,false,'',{'data-autofocus':modal.type==='confirm'||undefined}),action)},
        h('div',{className:'ba-form'},content,problem&&message(problem,'warn')));
      const choice=(id,name,desc,disabled=false)=>h('label',{key:id,className:'ba-choice','data-disabled':disabled},
        h('input',{type:'checkbox',value:id,disabled:busy||disabled,checked:modal.selection.includes(id),onChange:e=>
          update({selection:e.target.checked?[...modal.selection,id]:modal.selection.filter(v=>v!==id)})}),
        h('span',null,h('strong',null,name),desc&&h('small',null,desc)));
      const searchIn=(placeholder)=>h('input',{type:'search',value:modal.text,'aria-label':placeholder,placeholder,
        maxLength:160,onChange:e=>update({text:e.target.value})});
      function detailDialog(row){
        const keyValue=(label,value)=>h('div',{className:'ba-property'},h('span',null,label),h('span',null,value));
        return dialog('插件详情',addonKinds[row.kind],h(React.Fragment,null,
          h('div',{className:'ba-preview'},avatar(row),h('strong',null,row.name),statusTag(row)),
          h('p',null,row.description||'暂无简介'),
          h('div',{className:'ba-properties'},keyValue('版本',version(row)),keyValue('来源',addonSources[row.source]),
            row.id&&keyValue('扩展 ID',h('code',null,row.id)),row.kind==='browser'&&keyValue('应用环境',row.env_ids===null?
              '全部现有和未来环境':row.env_ids.map(id=>envs.find(e=>e.id===id)?.name||'已移除的环境').join('、')||'无可用环境'),
            keyValue('关联项目',row.related.map(item=>byKey.get(item.key)?.name).join('、')||'无')),
          row.reason&&message(row.reason),
          row.kind==='mcp'&&!row.version&&row.can_probe&&message('点击「测试连接」可查询服务是否提供版本信息。'),
          h('div',{className:'ba-shortcuts'},
            button('管理关联',()=>link(row),!data.can_link&&!row.related.length),
            row.kind==='browser'&&button('应用环境',()=>scope(row),!row.can_scope),
            row.kind==='browser'&&button('浏览器详情',()=>native('details',row.id)),
            row.options&&button('插件设置',()=>native('options',row.id),!row.enabled),
            row.can_probe&&button('测试连接',()=>change('probe',row)),
            row.can_restart&&button('重新连接',()=>change('restart',row)))));
      }
      function selectDialog(row){
        const editingScope=modal.type==='scope';
        const source=editingScope?envs:items.filter(item=>item.key!==row.key);
        const filtered=source.filter(item=>matches([item.name,item.id,addonKinds[item.kind]].join(' '),modal.text));
        const valid=editingScope?modal.selection.filter(id=>envs.some(env=>env.id===id)):modal.selection;
        const count=valid.length;
        const selectAll=editingScope&&modal.all;
        return dialog(editingScope?'应用环境':'管理关联',row.name,h(React.Fragment,null,
          editingScope?h('div',{className:'bl-filters ba-mode'},...[[true,'全部环境'],[false,'指定环境']].map(([all,label])=>
            button(label,()=>update({all}),false,'',{key:label,'aria-pressed':all===modal.all}))):
            message('可手动标记需要配合使用的项目。技能引用和同名提示会保留，卸载时仍需逐项确认。'),
          selectAll?message('此扩展会应用到所有现有和未来环境。'):
          h(React.Fragment,null,
            editingScope&&message('只选择允许使用此扩展的环境。已打开的网页可能需要重新加载。'),
            valid.length<modal.selection.length&&message('部分环境已被移除，保存时会清除失效项。','warn'),
            searchIn(editingScope?'搜索环境名称或编号':'搜索插件名称或类型'),
            h('div',{className:'ba-choices'},...filtered.map(item=>{
              if(editingScope)return choice(item.id,item.name,item.id);
              const reason=row.related.find(edge=>edge.key===item.key)?.reasons.filter(v=>v!=='手动关联');
              return choice(item.key,item.name,[addonKinds[item.kind],...(reason||[])].join(' · '),!data.can_link);
            }),!filtered.length&&message('没有匹配的项目。')),
            h('small',null,(editingScope?'已选环境 ':'手动关联 ')+count+' 项'))),
          button('保存',()=>editingScope?change('scope',row,{env_ids:selectAll?null:valid}):
            change('links',row,{targets:valid,links_revision:data.links_revision}),
          editingScope?!selectAll&&!count:!data.can_link,'lm-primary'));
      }
      const removed=()=>run('正在读取已卸载技能',async()=>{
        const result=await addonRequest({op:'removed'});
        show({type:'removed',rows:result.items,text:''});
      });
      function removedDialog(){
        const rows=modal.rows.filter(row=>matches(row.name,modal.text));
        return dialog('已卸载的 Skill','恢复后默认为停用，不会覆盖同名技能。',h(React.Fragment,null,
          modal.rows.length>6&&searchIn('搜索已卸载的技能'),
          !rows.length?message(modal.rows.length?'没有匹配项。':'暂无可恢复的本机技能。'):
            h('div',{className:'ba-choices'},...rows.map(row=>
              h('div',{className:'ba-removed',key:row.key},h('span',null,h('strong',null,row.name),
                h('small',null,version(row)+' · '+row.removed)),button('恢复',()=>change('restore',row))))),
          h('small',null,'此处只保留通过蓝豆卸载的本机 Skill。恢复时会重新识别技能引用。')));
      }
      function installDialog(){
        const target=modal.kind,mcp=target==='mcp',browser=target==='browser';
        const field=(name,label,placeholder)=>h('label',{className:'ba-field'},label,h('input',{value:modal[name],disabled:busy,
          placeholder,maxLength:name==='name'?32:4096,autoComplete:'off',spellCheck:false,onChange:e=>update({[name]:e.target.value})}));
        const blocked=browser&&!data?.can_install||mcp&&!data?.can_add_mcp;
        return dialog('添加插件',null,h(React.Fragment,null,
          h('div',{className:'bl-filters ba-mode'},...Object.entries(addonKinds).map(([id,label])=>
            button(label,()=>update({kind:id,path:''}),false,'',{key:id,'aria-pressed':target===id}))),
          mcp?h(React.Fragment,null,field('name','服务名称','如 design_tools'),field('url','Streamable HTTP 地址','https://example.com/mcp'),
            message(blocked?'当前 DSH 的 MCP 配置不可写。':'支持 HTTPS 和本机 HTTP，不要填写含密钥的地址。需要凭据或本地命令的服务可在 DSH 配置后回到这里管理。',blocked?'warn':'')):
          h(React.Fragment,null,
            field('path','本机文件夹路径',browser?'D:\\Extensions\\my-extension':'D:\\Skills\\my-skill'),
            message(browser?'使用包含 manifest.json 的已解压 Manifest V3 文件夹。安装后请保留此目录。':
              '选择以技能名命名且包含 SKILL.md 的文件夹。蓝豆会复制一份到 DSH 的技能目录。'),
            browser&&blocked&&message(data?.developer?'浏览器策略不允许加载扩展。':'请先在页面上开启开发者模式。','warn'),
            browser&&button('打开浏览器扩展页',()=>native('manager'),!data?.connected)),
          h('small',null,'只添加来自可信来源的插件。下一步可以核对信息。'),
          target==='skill'&&button('恢复已卸载的 Skill',removed)),
          button('下一步',()=>change('install',null,mcp?{kind:target,name:modal.name.trim(),url:modal.url.trim()}:
            {kind:target,path:modal.path.trim()},true),blocked||(mcp?!modal.name.trim()||!modal.url.trim():!modal.path.trim()),'lm-primary'));
      }
      function confirmDialog(){
        const p=modal.plan,{action,kind}=p,removing=action==='uninstall',installing=action==='install';
        const label=action==='developer'?p.name:removing?'确认卸载':installing?'确认安装':'确认启用';
        const warning=action==='developer'?(p.enabled?'开启后可加载本机扩展。此设置对整个浏览器生效。':'关闭后会收起浏览器扩展页的开发者工具。'):
          removing?({browser:'将从全部环境卸载此扩展，扩展保存的数据可能会被清除。',skill:'此技能会从 DSH 移出，在本机保留可恢复副本。',
            mcp:'将从 DSH 移除服务配置并断开连接。'})[kind]:
          kind==='browser'?'将从此目录加载代码。新扩展默认应用到所有环境。':
            kind==='mcp'?'启用后 DSH 会按配置连接服务或启动本地进程。':'安装后 DSH 可以读取此技能的说明和资源。';
        return dialog(label,action==='developer'?'浏览器设置':addonKinds[kind],h(React.Fragment,null,
          action!=='developer'&&h('div',{className:'ba-preview'},h('strong',null,p.name),p.version&&h('small',null,version(p))),
          installing&&p.description&&h('p',null,p.description),
          modal.path&&h('code',{className:'ba-path'},modal.path),
          !!p.permission_count&&h('section',{className:'ba-permissions'},h('strong',null,'权限和匹配范围 · '+p.permission_count),
            h('p',null,p.permissions.join('、'),p.permission_count>p.permissions.length?' 等，完整内容请核对 manifest.json':'')),
          message(warning,removing?'warn':''),
          !!p.errors?.length&&message('关联检查不完整。'+p.errors.join('。'),'warn'),
          !!p.related?.length&&h(React.Fragment,null,h('strong',null,'是否同时卸载关联项目？'),
            h('small',null,'默认保留其他项目。一起卸载可能影响仍在使用它们的插件。'),
            h('div',{className:'ba-choices'},...p.related.map(item=>choice(item.key,item.name,
              [addonKinds[item.kind],...item.reasons,item.others.length?'同时关联 '+item.others.join('、'):'',
                !item.can_uninstall?item.reason||'无法卸载':''].filter(Boolean).join(' · '),!item.can_uninstall))))),
          button(removing?(modal.selection.length?'卸载所选 '+(modal.selection.length+1)+' 项':'仅卸载此项'):
            action==='developer'?(p.enabled?'开启':'关闭'):label,
            ()=>run('正在'+addonActions[action],()=>submit(p,modal.selection)),false,removing?'ba-destructive':'lm-primary'));
      }
      const renderModal=()=>modal.type==='install'?installDialog():modal.type==='details'?detailDialog(modal.row):
        modal.type==='confirm'?confirmDialog():modal.type==='removed'?removedDialog():selectDialog(modal.row);
      const banner=problem||error||data?.errors?.join('。')||pending||note;
      return h('section',{className:'ba-view','aria-label':'拓展插件'},
        h('header',{className:'ba-header'},h('h2',null,'拓展插件'),
          data&&h('span',{className:'ba-sync','data-live':!!data.connected&&!error},error?'同步中断':data.connected?'浏览器已同步':'浏览器未连接'),
          h('div',{className:'ba-tools'},
            button(h(React.Fragment,null,'开发者模式',h('span',{className:'ba-track'})),()=>change('developer',null,{enabled:!data.developer},true),
              !data?.can_developer,'ba-switch',{role:'switch','aria-checked':!!data?.developer,'aria-label':'开发者模式'}),
            button(h(React.Fragment,null,glyph('external',15),'浏览器扩展页'),()=>native('manager'),!data?.connected,'ba-native'),
            kind==='skill'&&icon('history','已卸载的 Skill',removed),
            icon('refresh','刷新插件',()=>run('正在刷新',()=>refresh(false))),
            button(h(React.Fragment,null,glyph('plus',16),'添加插件'),install,!data,'lm-primary'))),
        h('div',{className:'ba-filter'},h('div',{className:'bl-filters','aria-label':'插件类型'},
          ...Object.entries({all:'全部',...addonKinds}).map(([id,label])=>
            button(h(React.Fragment,null,label,h('span',null,id==='all'?items.length:items.filter(item=>item.kind===id).length)),
              ()=>setKind(id),false,'',{key:id,'aria-label':label,'aria-pressed':kind===id,'data-filter':id}))),
          h('div',{className:'bl-search'},glyph('search',16),h('input',{type:'search',ref:search,'aria-label':'搜索插件',placeholder:'搜索名称、简介或 ID',
            maxLength:160,value:query,onChange:e=>setQuery(e.target.value)}),query&&icon('close','清除搜索',()=>{setQuery('');search.current?.focus();})),
          h(WorkspaceSelect,{'aria-label':'插件状态',icon:'filter',value:status,onChange:e=>setStatus(e.target.value)},
            ...Object.entries({all:'全部状态',enabled:'已启用',disabled:'已停用',linked:'有关联',issue:'需处理'}).map(([value,label])=>h('option',{key:value,value},label)))),
        banner&&!modal&&h('div',{className:'ba-flash','data-warning':!!(problem||error||data?.errors?.length),role:'status'},
          h('span',null,banner),!pending&&icon('close','关闭插件提示',()=>{setProblem('');setNote('');setError('');if(data?.errors?.length){
            setData(old=>({...old,errors:[]}));}})),
        h('div',{className:'ba-scroll',ref:view},
          !data&&!error?h('div',{className:'ba-empty',role:'status'},glyph('refresh',22),'正在读取插件…'):
          available.length?h('div',{className:'ba-grid'},...available.map(card)):
          h('div',{className:'ba-empty'},glyph('grid',28),h('strong',null,error?'插件列表暂时不可用':query||status!=='all'?'没有匹配的插件':'还没有'+(addonKinds[kind]||'插件')),
            error?button('重试',()=>refresh(false)):query||status!=='all'?button('清空筛选',()=>{setQuery('');setStatus('all');}):
              button('添加插件',install,false,'lm-primary'))),modal&&renderModal());
    }
    function LanEnvPanel({workspace=null}={}){
      const doc=workspace?.doc||document;
      const [state,refresh]=useEnvs(doc);
      const [runtime,setRuntime]=React.useState({states:{}});
      React.useEffect(()=>runtimeStatus.subscribe(setRuntime,doc),[doc]);
      React.useEffect(()=>{
        // A catalog change can arrive before the shared status poll, e.g.
        // after a batch import or creation outside the window.
        if(runtime.live_status==='ready'&&state.envs.some(row=>!runtime.states[row.env_id]))runtimeStatus.invalidate();
      },[state.envs]);
      const actualActive=runtime.live_status==='ready'?runtime.active:state.active;
      const [tab,setTab]=React.useState('envs'),[notice,setNotice]=React.useState(''),[busy,setBusy]=React.useState('');
      const gate=React.useRef(false),panel=React.useRef(null),content=React.useRef(null),editorReturn=React.useRef(null),scrollPositions=React.useRef({}),draftTimer=React.useRef(null),draftSequence=React.useRef(Promise.resolve());
      const [envDetail,setEnvDetail]=React.useState(''),[detailSection,setDetailSection]=React.useState('overview'),[editorSection,setEditorSection]=React.useState('basic');
      const [accountEditing,setAccountEditing]=React.useState(false),[accountDetail,setAccountDetail]=React.useState('');
      const [dataSection,setDataSection]=React.useState(''),[proxyDetail,setProxyDetail]=React.useState(false),[bulkDialog,setBulkDialog]=React.useState(false);
      const [fingerprintEnv,setFingerprintEnv]=React.useState(''),[fingerprintData,setFingerprintData]=React.useState(null);
      const [view,setView]=React.useState(()=>{try{return JSON.parse(localStorage.getItem('lm-workspace-view'))||{};}catch{return {};}});
      const query=view.query||'',group=view.group||'',proxyFilter=view.proxy||'',accountFilter=view.account||'',sort=view.sort||(state.environment_layout?.order?.length?'manual':'running'),scope=view.scope||'all';
      const [groupDialog,setGroupDialog]=React.useState(null),[confirmation,setConfirmation]=React.useState(null);
      const [sidebarHidden,setSidebarHidden]=React.useState(()=>!!workspace&&workspace.win.innerWidth<=652);
      const confirmInApp=(message,title='确认操作',accept='确认',extra=null)=>new Promise(resolve=>{
        const answer=ok=>{setConfirmation(null);resolve(ok);};
        setConfirmation({title,message,accept,extra,answer});
      });
      const environmentDrag=React.useRef(null);
      const layout=state.environment_layout||EMPTY_ENV_LAYOUT;
      const [more,setMore]=React.useState(false),[selected,setSelected]=React.useState([]),[page,setPage]=React.useState(0),[size,setSize]=React.useState(25);
      const [focusEnv,setFocusEnv]=React.useState(''),[form,setForm]=React.useState(null),[initial,setInitial]=React.useState(null),[editing,setEditing]=React.useState(false);
      const [accounts,setAccounts]=React.useState([]),[drafts,setDrafts]=React.useState([]),[proxyResult,setProxyResult]=React.useState(null),[errors,setErrors]=React.useState({});
      const [nodeLibrary,setNodeLibrary]=React.useState(null),[nodeEntry,setNodeEntry]=React.useState(null),[nodeDialog,setNodeDialog]=React.useState(false);
      const [nodeConfirmation,setNodeConfirmation]=React.useState(null),[nodeNotice,setNodeNotice]=React.useState('');
      const [maintenance,setMaintenance]=React.useState(null),[restore,setRestore]=React.useState(null),[restoreSource,setRestoreSource]=React.useState(null),[restoreIds,setRestoreIds]=React.useState([]);
      const [results,setResults]=React.useState([]),[job,setJob]=React.useState(null),[jobFilter,setJobFilter]=React.useState(false);
      const [savedDraft,setSavedDraft]=React.useState(null),[draftLoaded,setDraftLoaded]=React.useState(false),[draftPrompt,setDraftPrompt]=React.useState(false),[versions,setVersions]=React.useState(null);
      const pendingNewEnvironment=React.useRef(false);
      const [transferPassword,setTransferPassword]=React.useState(''),[transfer,setTransfer]=React.useState(null),[transferPreview,setTransferPreview]=React.useState(null);
      const [bulkGroup,setBulkGroup]=React.useState(''),[bulkTags,setBulkTags]=React.useState(''),[manualCodes,setManualCodes]=React.useState({}),[conflict,setConflict]=React.useState(null);
      const platforms=state.platforms||[],current=state.envs.find(e=>e.env_id===focusEnv);
      const screenKey=form?'editor:'+form.env_id:fingerprintEnv?'fingerprint:'+fingerprintEnv:tab==='envs'&&envDetail?'detail:'+envDetail+':'+detailSection:tab+':'+dataSection+':'+proxyDetail;
      React.useLayoutEffect(()=>{const el=content.current;if(el)el.scrollTop=scrollPositions.current[screenKey]||0;},[screenKey]);
      const rememberScroll=()=>{if(content.current)scrollPositions.current[screenKey]=content.current.scrollTop;};
      const btn=(text,fn,primary=false,disabled=false)=>h('button',{type:'button',onClick:fn,disabled:!!busy||disabled,className:primary?'lm-primary':''},text);
      const request=async(action,p={})=>{const r=await call(MANAGE+action,p);if(!r.ok&&!r.results)throw Object.assign(new Error(r.error||'操作失败，请重试'),{reply:r});return r;};
      const loadNodeLibrary=()=>request('proxy-library').then(setNodeLibrary);
      React.useEffect(()=>{
        if(tab==='proxy'||form&&editorSection==='network')loadNodeLibrary().catch(e=>setNodeNotice(e.message));
      },[tab,!!form,editorSection]);
      const savedConfiguration=(form,r)=>({...form,resources:{},fingerprint_seed:r.fingerprint_seed??form.fingerprint_seed,proxy:r.proxy??form.proxy,proxy_fields:r.proxy_fields??form.proxy_fields,proxy_route:r.proxy_route??form.proxy_route,revision:r.revision});
      const run=async(key,fn)=>{
        if(gate.current)return;
        gate.current=true;setBusy(key);setNotice('');
        try{await fn();}catch(e){
          const reply=e.reply;
          setNotice(e.message||'操作失败');
          if(reply?.library_changed)await loadLibrary().catch(()=>{});
          if(form&&reply?.section)setEditorSection(reply.section);
          if(reply?.partial&&reply.config_saved&&form){
            const persisted=savedConfiguration(form,reply);
            const pending={...form.resources};delete pending.proxy_ref;
            setInitial(persisted);setEditing(true);setForm({...persisted,resources:pending});
            runtimeStatus.invalidate();await refresh(true);
          }
          if(form&&Object.keys(reply?.field_errors||{}).length){
            setErrors(reply.field_errors);const keys=Object.keys(reply.field_errors);
            setEditorSection(keys.some(k=>k==='proxy'||k==='expected_exit_ip')?'network':
              keys.some(k=>['start_url','homepage','locale','accept_languages','fingerprint_seed'].includes(k))?'browser':'basic');
            if(content.current)content.current.scrollTop=0;
          }
          if(reply?.conflict){
            const fresh=await refresh(true);setConflict(fresh.envs?.find(x=>x.env_id===form?.env_id));
          }
        }finally{gate.current=false;setBusy('');}
      };
      const updateView=p=>{setView(old=>({...old,...p}));setPage(0);};
      const accountRead=React.useRef(0);
      const loadAccounts=async env=>{const attempt=++accountRead.current;if(!env){setAccounts([]);return;}const r=await request('accounts',{env_id:env});if(attempt===accountRead.current)setAccounts(r.accounts);};

      const [library,setLibrary]=React.useState(null),[libraryError,setLibraryError]=React.useState('');
      const [picker,setPicker]=React.useState(''),[binding,setBinding]=React.useState(null),[resourceEdit,setResourceEdit]=React.useState(null);
      const [inspecting,setInspecting]=React.useState(false),[profileTests,setProfileTests]=React.useState({});
      const libraryGeneration=React.useRef(0);
      const loadLibrary=async()=>{
        const generation=++libraryGeneration.current;
        try{
          const result=await request('resources');
          if(generation===libraryGeneration.current){
            setLibrary(old=>same(old,result)?old:result);
            setLibraryError('');
          }
          return result;
        }catch(e){
          if(generation===libraryGeneration.current)setLibraryError(e.message||'无法读取资料库');
          throw e;
        }
      };
      const resourceTab=tab==='accounts'||tab==='proxy';
      const resourceKind=tab==='accounts'?'account':'proxy';
      const needsLibrary=resourceTab||!!form&&['accounts','network'].includes(editorSection)||!!envDetail&&detailSection==='accounts';
      React.useEffect(()=>{
        if(needsLibrary)loadLibrary().catch(()=>{});
      },[needsLibrary,tab,state.envs]);
      const resourceRows=kind=>library?.[kind==='account'?'accounts':'proxies']||[];
      const findResource=(kind,id)=>resourceRows(kind).find(r=>r.library_id===id);
      const currentBinding=binding&&findResource(binding.kind,binding.id);
      const refreshResources=async()=>{
        runtimeStatus.invalidate();
        await Promise.all([loadLibrary(),refresh(true),focusEnv?loadAccounts(focusEnv):Promise.resolve()]);
      };
      const reviewUses=conflicts=>confirmInApp(
        conflicts.some(c=>c.duplicate)?
          '账号库已有相同登录账号。继续将使用库中的资料，本次输入不会覆盖原记录。':
          '以下资料已在其他环境使用，是否继续添加？',
        '确认复用','继续添加',h('div',{className:'bl-review'},...conflicts.map((c,index)=>
          h('div',{key:index},h('strong',null,resourceLabel(c.kind)+' · '+c.label),
            c.bindings.length?h(BindingLabels,{bindings:c.bindings}):h('p',{className:'lm-muted'},'当前未绑定环境'))),
          h('p',{className:'lm-muted'},'各环境单独保存网站登录状态。编辑共享资料时，所有绑定环境都会受到影响。')));
      const saveWithReview=async body=>{
        const approvals=new Set(body.resources?.approvals||[]);
        for(;;){
          try{
            return await request('save',{...body,resources:{...body.resources,approvals:[...approvals]}});
          }catch(e){
            const conflicts=e.reply?.usage_conflicts;
            if(!conflicts?.length||conflicts.every(c=>approvals.has(c.usage_token)))throw e;
            if(!await reviewUses(conflicts))return null;
            for(const c of conflicts)approvals.add(c.usage_token);
          }
        }
      };
      const resources=form?.resources||{};
      const accountRefs=resources.account_refs||[],detachRefs=resources.detach_accounts||[];
      const resourceChanges=!!(accountRefs.length||detachRefs.length||resources.proxy_ref);
      const patchResources=patch=>setForm(old=>({...old,resources:{...old.resources,...patch}}));
      const boundAccounts=resourceRows('account').filter(r=>r.bindings.some(b=>b.env_id===form?.env_id));
      const linkedProxy=resourceRows('proxy').find(r=>r.bindings.some(b=>b.env_id===form?.env_id));
      const chosenProxy=resources.proxy_ref&&findResource('proxy',resources.proxy_ref.library_id);
      const openPicker=kind=>run('resource-picker',async()=>{await loadLibrary();setPicker(kind);});
      const selectResource=(kind,row)=>run('select-resource',async()=>{
        const uses=row.uses.filter(b=>b.env_id!==form.env_id);
        const approvals=(resources.approvals||[]).filter(t=>kind!=='proxy'||t!==resources.proxy_ref?.usage_token);
        if(uses.length&&!approvals.includes(row.usage_token)&&!await reviewUses([{
          kind,label:resourceTitle(kind,row),bindings:uses}]))return;
        const patch={approvals:uses.length?[...new Set([...approvals,row.usage_token])]:approvals};
        if(kind==='account')patch.account_refs=[...accountRefs.filter(r=>r.library_id!==row.library_id),resourceRef(row)];
        else{
          patch.proxy_ref=resourceRef(row);
          setProxyResult(null);setErrors(old=>({...old,proxy:''}));
        }
        patchResources(patch);
        setPicker('');
      });
      const editResource=(kind,row=null)=>{
        setAccountDetail('');setNotice('');
        const value=kind==='account'?(row?{...row,password:'',otp_secret:''}:freshAccount()):
          {name:row?.automatic_name?'':row?.name||'',proxy_fields:{scheme:'http',host:'',port:'',username:'',...row?.proxy_fields,password:''},
           proxy_route:row?.proxy_route||{transit:false,landing:true,node_id:''}};
        setResourceEdit({kind,row,value,dirty:false});
      };
      const changeResource=value=>{setResourceEdit(old=>({...old,value,dirty:true}));setNotice('');};
      const dismissResource=async()=>{
        if(resourceEdit?.dirty&&!await confirmInApp('本次填写的内容尚未保存，确定放弃？','放弃编辑','放弃'))return;
        setResourceEdit(null);setNotice('');
      };
      const saveResource=()=>run('save-resource',async()=>{
        const {kind,row,value}=resourceEdit,account=kind==='account';
        const used=row?.bindings?.length>0;
        if(used&&!await confirmInApp(account?'修改将同步到以下环境。各自的网站会话仍然独立。':
          '修改将同步到以下环境。线路变更后，运行中的环境需要重启环境网络才能使用新代理。',
          '确认修改'+resourceLabel(kind),'保存修改',h(BindingLabels,{bindings:row.bindings})))return;
        const result=await request('resources',{action:'save-'+kind,...(row?resourceRef(row):{}),
          ...(account?{account:value}:value),confirm_bound:used});
        setResourceEdit(null);
        if(!account)setProfileTests(old=>({...old,[result.library_id]:null}));
        await refreshResources();
        setNotice(result.updated_environments?.length?'已更新 '+result.updated_environments.length+' 个环境的代理配置，运行中的环境请重启环境网络。':
          resourceLabel(kind)+(row?'已更新':'已添加到'+resourceLabel(kind)+'库'));
      });
      const removeResource=(kind,row)=>run('delete-resource',async()=>{
        if(row.bindings.length){
          setBinding({kind,id:row.library_id});setNotice('请先解绑所有环境，再删除'+resourceLabel(kind)+'。');return;
        }
        if(!await confirmInApp('确定从本机删除“'+resourceTitle(kind,row)+'”？'+
          (kind==='account'?'已保存的账号凭据也会被删除，网站数据保留。':'此操作无法撤销。'),
          '删除'+resourceLabel(kind),'删除'))return;
        await request('resources',{action:'delete-'+kind,...resourceRef(row)});
        await refreshResources();setNotice(resourceLabel(kind)+'已删除');
      });
      const bindToEnvironment=(kind,row,env)=>run('bind-resource',async()=>{
        if(kind==='proxy'&&canTestProxy(env)&&!await confirmInApp(
          '“'+env.display_name+'” 正在使用 '+proxyLabel(env)+'，继续将替换该环境的原代理。原代理仍保留在代理库。',
          '替换环境代理','继续'))return;
        const result=await saveWithReview({env_id:env.env_id,revision:env.revision,allow_duplicate_name:true,
          resources:kind==='account'?{account_refs:[resourceRef(row)]}:{proxy_ref:resourceRef(row)}});
        if(!result)return;
        await refreshResources();setNotice('已绑定到 '+env.display_name+(kind==='proxy'&&running(env)?'，重启环境网络后生效。':''));
      });
      const unbindResource=(kind,row,env)=>run('unbind-resource',async()=>{
        const label=environmentLabel(env);
        if(!await confirmInApp(kind==='account'?'从“'+label+'”解绑此账号？账号库资料和网站数据将保留。':
          '“'+label+'” 将改为直连并清除预期出口 IP。下次连接将使用本机网络，原代理保留在代理库。',
          '解绑'+resourceLabel(kind),kind==='account'?'确认解绑':'解绑并直连'))return;
        await request('resources',{action:'unbind-'+kind,...resourceRef(row),env_id:env.env_id});
        setAccountDetail('');await refreshResources();
        setNotice('已从 '+env.display_name+' 解绑'+(kind==='proxy'&&runtime.states[env.env_id]?.running?'，重启环境网络后生效。':''));
      });
      const testProfile=row=>run('test-profile',async()=>{
        const result=await call(MANAGE+'proxy-test',{proxy_ref:resourceRef(row)});
        setProfileTests(old=>({...old,[row.library_id]:result}));
        setNotice(result.ok?'代理可用 · '+result.exit_ip+' · '+result.latency_ms+' ms':result.error||'代理检测失败');
      });

      const openFingerprint=env=>run('fingerprint',async()=>{rememberScroll();setFingerprintEnv(env.env_id);setFingerprintData(null);setNotice('');setFingerprintData(await request('fingerprint',{env_id:env.env_id}));});
      const viewFingerprintFromEditor=env=>run('fingerprint-editor',async()=>{const draft=draftValue();await flushDraft();setSavedDraft(draft);setForm(null);setDrafts([]);setTab('envs');setEnvDetail(env.env_id);setDetailSection('browser');setFingerprintEnv(env.env_id);setFingerprintData(await request('fingerprint',{env_id:env.env_id}));setNotice('编辑草稿已保存在本机，可从提示继续编辑');});
      const loadMaintenance=async()=>setMaintenance(await request('maintenance'));
      const enqueueDraft=(action,data={})=>{draftSequence.current=draftSequence.current.catch(()=>{}).then(()=>request('draft',{action,...data}));return draftSequence.current;};
      const draftValue=()=>({form,initial,editing,drafts,focusEnv,tab,editorSection,editorReturn:editorReturn.current,at:Date.now()});
      const hasDraft=!!drafts.length||!!form&&(resourceChanges||!same(configOf(form),configOf(initial))||!!form.allow_duplicate_name!==!!initial?.allow_duplicate_name);
      const flushDraft=()=>{clearTimeout(draftTimer.current);return hasDraft?enqueueDraft('save',{draft:draftValue()}):Promise.resolve();};
      React.useEffect(()=>{
        if(!state.loading&&!state.envs.some(env=>env.env_id===focusEnv)){
          setFocusEnv(state.active||state.envs[0]?.env_id||'');
        }
        const ids=new Set(state.envs.map(e=>e.env_id));
        setSelected(old=>old.every(id=>ids.has(id))?old:old.filter(id=>ids.has(id)));
      },[state.envs,state.active]);
      React.useEffect(()=>{if(focusEnv)loadAccounts(focusEnv).catch(e=>setNotice(e.message));},[focusEnv]);
      React.useEffect(()=>{request('draft').then(r=>setSavedDraft(r.draft)).catch(()=>{}).finally(()=>setDraftLoaded(true));request('proxy-job').then(r=>setJob(r.job)).catch(()=>{});},[]);
      React.useEffect(()=>{if(!draftLoaded||!pendingNewEnvironment.current)return;pendingNewEnvironment.current=false;if(savedDraft)setDraftPrompt(true);else begin();},[draftLoaded,savedDraft]);
      React.useEffect(()=>{try{localStorage.setItem('lm-workspace-view',JSON.stringify(view));}catch{}},[view]);
      React.useEffect(()=>{if(!hasDraft)return;clearTimeout(draftTimer.current);draftTimer.current=setTimeout(()=>enqueueDraft('save',{draft:draftValue()}).catch(()=>setNotice('草稿未保存，请保持当前页面并重试')),500);return()=>clearTimeout(draftTimer.current);},[form,drafts]);
      React.useLayoutEffect(()=>{
        if(!workspace)return;
        workspace.keepDraft=hasDraft?()=>{flushDraft().catch(()=>{});}:null;
        return()=>{workspace.keepDraft=null;};
      },[workspace,form,drafts,hasDraft]);
      const dismiss=()=>run('dismiss',async()=>{await flushDraft();workspace.keepDraft=null;workspace.win.close();});
      const returnToBrowser=(env,session)=>{
        runtimeStatus.setActive(env,session||env);
        runtimeStatus.invalidate();
        if(workspace){workspace.keepDraft=null;workspace.win.close();}
      };
      React.useEffect(()=>{if(!job||!['running','cancelling'].includes(job.status))return;let stop=false,t;const poll=async()=>{try{const r=await request('proxy-job',{job_id:job.id});if(!stop){if(!r.job)setNotice('上次检测记录已过期，可重新检测');setJob(r.job);if(r.job&&['running','cancelling'].includes(r.job.status))t=setTimeout(poll,700);else refresh();}}catch{if(!stop){setNotice('检测状态暂时断开，正在重连，不会重复提交检测');t=setTimeout(poll,2000);}}};t=setTimeout(poll,500);return()=>{stop=true;clearTimeout(t);};},[job?.id,job?.status]);
      const goto=(next,env)=>run('navigate',async()=>{rememberScroll();setInspecting(false);await flushDraft();if(hasDraft)setSavedDraft(draftValue());setForm(null);setDrafts([]);setTab(next);setDataSection('');setProxyDetail(false);setFingerprintEnv('');setFingerprintData(null);setAccountDetail('');setAccountEditing(false);setEnvDetail('');setResults([]);if(env)setFocusEnv(env);if(next==='data')await loadMaintenance();});
      const freshAccount=()=>({client_id:crypto.randomUUID(),platform_id:'',login:'',username:'',url:'',password_action:'keep',otp_secret_action:'keep'});
      const beginEditor=async(env,copy=false,section='basic')=>{
        const f=env?{...configOf(env),revision:env.revision}:
          {...configOf({}),proxy:'direct',group:group&&groups.includes(group)?group:''};
        if(!env||copy){
          const suggestion=await request('suggest-name');
          f.env_id=suggestion.env_id;
          f.display_name=suggestion.display_name;
          f.fingerprint_seed='';
          delete f.revision;
        }
        editorReturn.current={tab,envDetail,dataSection,proxyDetail};
        setEditorSection(section);setForm(f);setInitial(f);setEditing(!!env&&!copy);
        setDrafts([]);setErrors({});setProxyResult(null);setConflict(null);
        setNotice(copy?'已复制配置，代理仍沿用来源。账号、网站登录数据和原指纹不会复制。':'');
        if(content.current)content.current.scrollTop=0;
      };
      const begin=(env,copy=false,section='basic')=>run('editor',async()=>{rememberScroll();await flushDraft();await beginEditor(env,copy,section);});
      const beginNewEnvironment=()=>{if(!draftLoaded){pendingNewEnvironment.current=true;setNotice('正在检查未完成草稿…');return;}if(savedDraft){setDraftPrompt(true);return;}begin();};
      React.useEffect(()=>{
        const consume=()=>{
          if(!pendingEnvironmentCreate||gate.current)return;
          pendingEnvironmentCreate=false;
          if(form||drafts.length||doc.querySelector('.bw-dialog')){
            setNotice('请先完成当前编辑，或选择稍后继续');return;
          }
          beginNewEnvironment();
        };
        window.addEventListener('lan-env-create',consume);consume();
        return()=>window.removeEventListener('lan-env-create',consume);
      },[busy,draftLoaded,savedDraft,form,drafts,group]);
      const removeAccountDraft=i=>run('remove-draft',async()=>{const next=drafts.filter((_,j)=>j!==i);setDrafts(next);clearTimeout(draftTimer.current);if(!form&&!next.length){setAccountEditing(false);setSavedDraft(null);await enqueueDraft('clear');}else await enqueueDraft('save',{draft:{...draftValue(),drafts:next}});});
      const accountEditor=h(React.Fragment,null,...drafts.map((a,i)=>h(AccountFields,{key:a.client_id||a.account_id,value:a,platforms,onChange:v=>setDrafts(old=>old.map((x,j)=>j===i?v:x)),onRemove:()=>removeAccountDraft(i)})),btn('＋ 继续添加账号',()=>setDrafts(old=>[...old,freshAccount()])));
      const saveAccounts=async env=>{if(!drafts.length)return true;if(drafts.every(d=>!d.account_id)){const owner=state.envs.find(e=>e.env_id===env);if(!owner)throw Error('请选择有效环境');const saved=await saveWithReview({env_id:env,revision:owner.revision,allow_duplicate_name:true,resources:{new_accounts:drafts}});if(!saved)return false;setDrafts([]);setResults([]);await loadAccounts(env);await loadLibrary();return true;}const r=await request('accounts',{action:'save',env_id:env,accounts:drafts});setResults(r.results.map(r=>({...r,label:r.account?.login||drafts.find(d=>d.client_id===r.client_id)?.login||r.account_id})));const failed=r.results.filter(r=>!r.ok);setDrafts(drafts.filter(d=>failed.some(r=>r.client_id===d.client_id||r.account_id&&r.account_id===d.account_id)).map(d=>({...d,error:failed.find(r=>r.client_id===d.client_id||r.account_id===d.account_id)?.error})));await loadAccounts(env);return r.ok;};
      const savedMessage=fields=>fields?.some(field=>field!=='proxy')
        ?'已保存，浏览器身份设置需重启蓝豆浏览器后生效。'
        :fields?.includes('proxy')?'已保存，重启此环境后使用新代理。':'环境和账号已保存';
      const save=async open=>{setErrors({});const r=await saveWithReview({...form,create_only:!editing,allow_duplicate_name:!!form.allow_duplicate_name,resources:{...resources,new_accounts:drafts}});if(!r)return;setEditing(true);const savedForm=savedConfiguration(form,r);setInitial(savedForm);setForm(savedForm);let testWarning='';if(proxyResult?.receipt&&proxyResult.formKey===proxyKey()){try{await request('proxy-attach',{env_id:form.env_id,receipt:proxyResult.receipt});}catch{testWarning='；检测记录未关联，请在代理页重新检测';}}const env=form.env_id;if(!editing){updateView({query:'',scope:'all',group:'',proxy:'',account:''});setDetailSection('overview');}setFocusEnv(env);setEnvDetail(env);setTab('envs');setProxyDetail(false);setDataSection('');setForm(null);setDrafts([]);setSavedDraft(null);clearTimeout(draftTimer.current);await enqueueDraft('clear');runtimeStatus.invalidate();await refresh(true);setNotice((editing?savedMessage(r.restart_required):'环境已创建')+testWarning);if(r.warning)setNotice(r.warning);if(resources.account_refs?.length||drafts.length||detachRefs.length)await loadAccounts(env);if(open){
        if(editing&&r.restart_required?.includes('proxy')){
          const restarted=await request('restart-environment',{env_id:env});
          setNotice(restarted.message);await refresh();
        }else{const result=await request('open',{env_id:env});returnToBrowser(env,result.session_env_id);}
      }};
      const input=(key,label,wide=false)=>h('label',{className:'lm-field'+(wide?' lm-wide':'')},h('span',null,label),h(key==='notes'?'textarea':'input',{name:key,value:form?.[key]||'',disabled:!!busy,
        onFocus:key==='display_name'&&!editing&&form.display_name===form.env_id?e=>e.currentTarget.select():undefined,
        onChange:e=>{setForm({...form,[key]:e.target.value});setErrors({...errors,[key]:''});if(['proxy','expected_exit_ip'].includes(key))setProxyResult(null);},'aria-invalid':!!errors[key]}),errors[key]&&h('small',{role:'alert',className:'lm-error'},errors[key]));
      const select=(label,value,fn,opts)=>h('label',{className:'lm-field'},h('span',null,label),h(WorkspaceSelect,{'aria-label':label,value,onChange:e=>fn(e.target.value)},...opts.map(([v,t])=>h('option',{key:v,value:v},t))));
      const envPicker=select('选择环境',focusEnv,v=>{setAccountDetail('');if(drafts.length){setNotice('请先保存或取消当前账号编辑，再切换环境');return;}setAccounts([]);setFocusEnv(v);setResults([]);},state.envs.map(e=>[e.env_id,environmentLabel(e)]));
      const download=(value,name)=>{const u=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));const a=doc.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
      const file=(label,fn)=>h(WorkspaceFile,{label,disabled:!!busy,onFile:f=>run('import',async()=>{
        if(f.size>4*1024*1024)throw Error('文件不能超过 4MB');
        let parsed;
        try{parsed=JSON.parse((await f.text()).replace(/^\uFEFF/,''));}catch{throw Error('内容不是有效的 JSON 文件，请检查后重试');}
        await fn(parsed);
      })});
      const startJob=ids=>run('inspection',async()=>{const rid=crypto.randomUUID();let r;try{r=await request('proxy-job',{action:'start',env_ids:ids,request_id:rid});}catch(e){const recovered=await request('proxy-job');if(recovered.job?.request_id===rid||e.reply?.job)r={job:e.reply?.job||recovered.job};else throw e;}rememberScroll();setJob(r.job);setProxyDetail(true);setTab('proxy');});
      const accountAction=(a,action)=>run('account-'+action,async()=>{if(action==='open')await flushDraft();const r=await request('accounts',{env_id:focusEnv,account_id:a.account_id,action,code:manualCodes[a.account_id]||''});if(action==='open'&&workspace){returnToBrowser(focusEnv,r.session_env_id);return;}setManualCodes(old=>({...old,[a.account_id]:''}));setNotice(r.message||'操作完成');await loadAccounts(focusEnv);await refresh();});
      const status=e=>e.proxy_test?.stale?'历史检测已过期':e.proxy_test?.status==='success'?'最近检测通过':e.proxy_test?.status==='mismatch'?'出口不符':e.proxy_test?.status==='failed'?'检测失败':['','direct'].includes(e.proxy)?'直接连接':e.proxy==='system'?'系统代理':'尚未检测';
      const canTestProxy=e=>!!e.proxy&&!['direct','system'].includes(e.proxy);
      const proxyLabel=e=>e.proxy_route?.node_name||e.proxy_fields?.host||(e.proxy==='system'?'系统代理':canTestProxy(e)?'自定义代理':'直接连接');
      const accountStatus={saved:'资料已保存',unknown:'登录状态待检查',login_required:'等待登录',verification_required:'需要验证',user_confirmed:'你已确认网站登录'};
      const resultView=results.length>0&&h('section',{className:'lm-notice','aria-label':'操作结果'},...results.map((r,i)=>h('div',{key:i,className:r.ok?'':'lm-error'},(r.label||r.env_id||r.account_id||'条目')+'：'+(r.ok?'已完成':r.error||'未执行'))));
      const groups=React.useMemo(()=>environmentGroups(state.envs,layout),[state.envs,layout.groups]);
      const tree=React.useMemo(()=>groupTree(groups,layout),[groups,layout.group_parents,layout.group_labels]);
      const groupOptions=React.useMemo(()=>[['','未分组'],...tree.ordered.map(key=>[key,tree.path(key)])],[tree]);
      const running=e=>runtime.states[e.env_id]?.running===true;
      const counts=React.useMemo(()=>{
        const byGroup=new Map();
        let live=0;
        const add=key=>byGroup.set(key,(byGroup.get(key)||0)+1);
        for(const row of state.envs){
          const key=row.group||'';
          add(key);
          if(tree.parents.has(key))add(tree.parents.get(key));
          if(running(row))live++;
        }
        return {live,byGroup};
      },[state.envs,tree,runtime.states]);
      const activeGroup=group&&groups.includes(group)?group:'';
      const sectionLabel=activeGroup?tree.label(activeGroup):scope==='running'?'运行中':scope==='ungrouped'?'未分组':'全部环境';
      const changeScope=(scope='all',group='')=>{if(panel.current?.clientWidth<=652)setSidebarHidden(true);updateView({scope,group});if(content.current)content.current.scrollTop=0;};
      const orderedRows=React.useMemo(()=>{
        const byName=compareEnvironmentNames,rows=state.envs.slice();
        if(sort==='manual')return rows.sort(manualEnvironmentCompare(layout));
        if(sort==='running'){
          const priority=row=>row.env_id===actualActive?0:running(row)?1:2;
          return rows.sort((a,b)=>priority(a)-priority(b)||byName(a,b));
        }
        if(sort==='updated')return rows.sort((a,b)=>(b.updated_at||0)-(a.updated_at||0)||byName(a,b));
        if(sort==='recent')return rows.sort((a,b)=>(b.last_used_at||0)-(a.last_used_at||0)||byName(a,b));
        return rows.sort(byName);
      },[state.envs,layout.order,sort,sort==='running'&&runtime.states,sort==='running'&&actualActive]);
      const searchText=React.useMemo(()=>new WeakMap(),[state.envs,tree]);
      const filtering=!!(query||proxyFilter||accountFilter);
      const collapsed=layout.collapsed||EMPTY_COLLAPSED_GROUPS;
      const shown=React.useMemo(()=>{
        const needle=query.trim().toLowerCase();
        return orderedRows.filter(env=>{
          if(activeGroup&&env.group!==activeGroup&&tree.parents.get(env.group)!==activeGroup)return false;
          if(scope==='running'&&!running(env)||scope==='ungrouped'&&env.group)return false;
          if(proxyFilter&&!(proxyFilter==='failed'?['failed','mismatch'].includes(env.proxy_test?.status):!env.proxy_test||env.proxy_test.stale))return false;
          if(accountFilter&&!(accountFilter==='yes'?env.account_count>0:!env.account_count))return false;
          if(!needle)return true;
          if(!searchText.has(env))searchText.set(env,[env.display_name,env.env_id,tree.path(env.group),env.tags,env.notes,
            ...(env.accounts||[]).flatMap(account=>[account.platform,account.login,account.username,account.label])].join(' ').toLowerCase());
          return searchText.get(env).includes(needle);
        });
      },[orderedRows,searchText,query,activeGroup,scope,proxyFilter,accountFilter,tree,scope==='running'&&runtime.states]);
      const pageCount=Math.max(1,Math.ceil(shown.length/size)),actualPage=Math.min(page,pageCount-1);
      const visible=shown.slice(actualPage*size,(actualPage+1)*size);
      const chosen=React.useMemo(()=>new Set(selected),[selected]);
      const selectedLive=React.useMemo(()=>state.envs.filter(row=>chosen.has(row.env_id)&&running(row)),[chosen,state.envs,runtime.states]);
      const persistLayout=async changes=>{
        try{await request('layout',{expected_layout:layout,...changes});}
        finally{await refresh(true);}
      };
      const toggleGroup=key=>run('toggle-group',()=>persistLayout({
        collapsed:collapsed.includes(key)?collapsed.filter(k=>k!==key):[...collapsed,key]
      }));
      const moveGroup=(key,offset)=>run('move-group',async()=>{
        const siblings=tree.children.get(tree.parents.get(key))||tree.roots;
        const other=siblings[siblings.indexOf(key)+offset];
        if(!other)return;
        const next=groups.map(item=>item===key?other:item===other?key:item);
        await persistLayout({groups:next});
      });
      const moveEnvironment=(id,name,anchor='',after=false)=>{
        const row=state.envs.find(item=>item.env_id===id);
        if(!row||id===anchor)return;
        const changed=(row.group||'')!==name;
        if(!changed&&!anchor){setGroupDialog(null);return;}
        run('move-environment',async()=>{
          if(changed){
            try{await request('save',{env_id:id,revision:row.revision,group:name,allow_duplicate_name:true});}
            catch(error){
              if(groupDialog?.id!==id)throw error;
              setGroupDialog({...groupDialog,error:error.message||'移动失败，请刷新后重试'});
              if(error.reply?.conflict)await refresh(true);
              return;
            }
          }
          setGroupDialog(null);
          if(anchor){
            try{
              const order=environmentOrderAfterMove(orderedRows,id,anchor,after);
              await persistLayout({order});
              setView(old=>({...old,sort:'manual'}));
            }catch(error){if(changed)throw new Error('环境已移动，但排序保存失败。'+error.message);throw error;}
          }else await refresh(true);
          setNotice(changed?'已移至「'+tree.path(name)+'」':'已保存排序');
        });
      };
      const newGroup=(parent='')=>{setNotice('');setGroupDialog({parent,name:''});};
      const removeGroup=key=>run('delete-group',async()=>{
        if(!await confirmInApp('仅删除空分组「'+tree.label(key)+'」。','删除分组','删除'))return;
        const labels=new Map(tree.labels),parents=new Map(tree.parents);
        labels.delete(key);parents.delete(key);
        await persistLayout({groups:groups.filter(k=>k!==key),group_labels:Object.fromEntries(labels),
          group_parents:Object.fromEntries(parents),collapsed:collapsed.filter(k=>k!==key)});
        if(group===key)changeScope();
      });
      const saveGroup=()=>{
        const {id,key,parent='',name}=groupDialog;
        if(id){moveEnvironment(id,name);return;}
        const label=name.trim();
        if(!label)return;
        if(groups.some(k=>k!==key&&(tree.parents.get(k)||'')===parent&&tree.label(k)===label)){
          setGroupDialog({...groupDialog,error:'这一级已存在同名分组'});return;
        }
        run('save-group',async()=>{
          // Native definitions retain their group key across renames. Existing
          // names containing slashes are never parsed as directory paths.
          const path=parent?tree.label(parent)+' / '+label:label;
          const next=key||(path.length<=80&&!groups.includes(path)?path:'group-'+crypto.randomUUID());
          const parents=new Map(tree.parents),labels=new Map(tree.labels);
          if(parent)parents.set(next,parent);else parents.delete(next);
          if(next!==label)labels.set(next,label);else labels.delete(next);
          try{
            await persistLayout({groups:key?groups:[...groups,next],group_labels:Object.fromEntries(labels),
              group_parents:Object.fromEntries(parents),collapsed:collapsed.filter(k=>k!==parent)});
          }catch(error){setGroupDialog({...groupDialog,error:error.message});return;}
          setGroupDialog(null);
          if(!key)updateView({scope:'all',group:next,query:'',proxy:'',account:''});
        });
      };
      const requestClose=rows=>run('close-environments',async()=>{
        const env_ids=rows.map(e=>e.env_id);
        const sync=()=>{runtimeStatus.invalidate();return refresh(true);};
        try{
          const plan=await request('close',{action:'preview',env_ids});
          const title=rows.length===1?'关闭「'+rows[0].display_name+'」？':'关闭 '+rows.length+' 个环境？';
          const description='将关闭 '+plan.tab_count+' 个标签页'+(plan.account_session_count?'，其中包括 '+plan.account_session_count+' 个账号会话':'')+'。请先保存网页中未提交的内容。';
          const extra=h(React.Fragment,null,
            rows.length>1&&h('ul',{className:'bw-close-list'},...rows.map(row=>h('li',{key:row.env_id},row.display_name,row.display_name!==row.env_id&&h('small',null,row.env_id)))),
            h('p',{className:'lm-muted'},'环境配置、账号和网站数据会保留，稍后可以重新打开。'));
          if(!await confirmInApp(description,title,'确认关闭',extra))return;
          const result=await request('close',{action:'apply',env_ids,preview_token:plan.preview_token});
          runtimeStatus.setActive(result.active,result.active_session);
          setSelected(old=>old.filter(id=>!env_ids.includes(id)));
          setNotice(result.warning||'已关闭 '+result.environment_count+' 个环境，共 '+result.tab_count+' 个标签页');
        }catch(error){
          if(error.reply?.pending&&workspace){
            const leave=await confirmInApp(error.message,'还有页面未关闭','回到网页');
            if(leave)workspace.win.close();
          }
          throw error;
        }finally{await sync();}
      });
      const clearEnvironmentDrag=React.useCallback(()=>{
        const drag=environmentDrag.current;
        if(!drag)return;
        delete drag.source.dataset.dragging;
        if(drag.target)delete drag.target.dataset.drop;
        environmentDrag.current=null;
      },[]);
      React.useEffect(()=>clearEnvironmentDrag,[screenKey,clearEnvironmentDrag]);
      const dropProps=(name,id='')=>{
        const accepts=()=>{
          const drag=environmentDrag.current;
          return drag?.source.isConnected&&!gate.current&&(id?drag.id!==id:drag.group!==name)?drag:null;
        };
        const edge=event=>{
          const rect=event.currentTarget.getBoundingClientRect();
          return event.clientY>rect.top+rect.height/2?'after':'before';
        };
        return {
          onDragOver:event=>{
            const drag=accepts();
            if(!drag)return;
            event.preventDefault();event.dataTransfer.dropEffect='move';
            const target=event.currentTarget,next=id?edge(event):'group';
            if(drag.target!==target){if(drag.target)delete drag.target.dataset.drop;drag.target=target;}
            if(target.dataset.drop!==next)target.dataset.drop=next;
          },
          onDragLeave:event=>{
            const drag=environmentDrag.current,target=event.currentTarget;
            if(drag?.target!==target||event.relatedTarget?.nodeType&&target.contains(event.relatedTarget))return;
            delete target.dataset.drop;drag.target=null;
          },
          onDrop:event=>{
            const drag=accepts();
            if(!drag)return;
            event.preventDefault();
            const after=!!id&&(drag.target===event.currentTarget?drag.target.dataset.drop:edge(event))==='after';
            clearEnvironmentDrag();moveEnvironment(drag.id,name,id,after);
          },
        };
      };
      const proxyParts=(resources.proxy_ref?chosenProxy?.proxy_fields:null)||form?.proxy_fields||(()=>{try{const u=new URL(form?.proxy);return{host:u.hostname,port:u.port||(u.protocol==='http:'?'80':u.protocol==='https:'?'443':''),username:'',password:'',scheme:u.protocol.slice(0,-1)};}catch{return{host:'',port:'',username:'',password:''};}})();
      const proxyRoute=(resources.proxy_ref?chosenProxy?.proxy_route:null)||form?.proxy_route||{transit:false,landing:!!proxyParts.host,node_id:'',unproxied:form?.proxy==='system'?'system':'direct'};
      const updateProxyFields=patch=>{
        setForm(old=>({...old,...patch}));
        setErrors(old=>({...old,proxy:''}));setProxyResult(null);
      };
      const editNodeEntry=changes=>{
        setNodeEntry(old=>({...old,...changes}));
        setNodeConfirmation(null);
      };
      const importNodes=payload=>run('node-library',async()=>{
        setNodeNotice('');
        const result=await request('proxy-library',payload);
        if(result.confirm_providers){
          setNodeConfirmation({payload,hosts:result.confirm_providers,approval:result.provider_approval});
          return;
        }
        setNodeLibrary(result);setNodeConfirmation(null);setNodeEntry(null);
        const rejected=Object.entries(result.rejected||{}).map(([reason,count])=>reason+' '+count+' 项');
        setNodeNotice('已导入 '+result.imported.length+' 个节点'+(result.removed_count?'，失效 '+result.removed_count+' 个': '')+
                      (rejected.length?'。'+rejected.join('，'):''));
      });
      const nodeLibraryEditor=()=>h('div',{className:'lm-node-library'},
        nodeLibrary&&h('p',{className:'lm-muted'},nodeLibrary.nodes.length+' 个可用节点'),
        nodeNotice&&h('p',{role:'status'},nodeNotice),
        nodeLibrary?.core_ready===false&&h('p',{className:'lm-muted'},'蓝豆内置代理组件缺失，请重新安装或构建蓝豆。'),
        ...((nodeLibrary?.sources||[]).map(source=>h('div',{key:source.id,className:'lm-result'},h('span',null,source.name),
          source.refreshable&&btn('刷新订阅',()=>importNodes({action:'refresh',source_id:source.id}))))),
        !nodeEntry&&btn('添加订阅或节点',()=>editNodeEntry({mode:'url',name:'',url:'',text:''})),
        nodeEntry&&h('div',{className:'lm-section'},
          h('label',{className:'lm-field'},h('span',null,'来源名称'),h('input',{value:nodeEntry.name,maxLength:120,autoComplete:'off',onChange:e=>editNodeEntry({name:e.target.value})})),
          h('label',{className:'lm-field'},h('span',null,'导入方式'),h(WorkspaceSelect,{value:nodeEntry.mode,onChange:e=>editNodeEntry({mode:e.target.value})},
            h('option',{value:'url'},'订阅地址'),h('option',{value:'text'},'粘贴内容或选择文件'))),
          nodeEntry.mode==='url'
            ?h('label',{className:'lm-field'},h('span',null,'订阅 URL'),h('input',{type:'password',value:nodeEntry.url,autoComplete:'off',onChange:e=>editNodeEntry({url:e.target.value})}))
            :h(React.Fragment,null,
              h('label',{className:'lm-field'},h('span',null,'Clash YAML 或分享链接'),h('textarea',{value:nodeEntry.text,rows:4,spellCheck:false,autoComplete:'off',onChange:e=>editNodeEntry({text:e.target.value})})),
              h(WorkspaceFile,{label:'导入 YAML / TXT',disabled:!!busy,onFile:file=>run('node-file',async()=>{
                if(file.size>2*1024*1024)throw Error('文件不能超过 2 MB');
                editNodeEntry({text:await file.text()});
              })})),
          btn('导入节点',()=>importNodes({action:'import',name:nodeEntry.name,...(nodeEntry.mode==='url'?{url:nodeEntry.url}:{text:nodeEntry.text})}),true,
              !(nodeEntry.mode==='url'?nodeEntry.url:nodeEntry.text))),
        nodeConfirmation&&h('div',{className:'lm-notice'},h('p',null,'此订阅还需要从以下来源获取 Provider 节点。'+nodeConfirmation.hosts.join('、')),
          btn('确认读取 Provider',()=>importNodes({...nodeConfirmation.payload,provider_approval:nodeConfirmation.approval}),true),
          btn('取消',()=>setNodeConfirmation(null))));
      const proxyKey=()=>JSON.stringify([form.proxy,form.proxy_fields,form.proxy_route,resources.proxy_ref]);
      const testRoute=transitOnly=>run('proxy',async()=>{
        const route=transitOnly?{...proxyRoute,landing:false}:proxyRoute;
        const result=await call(MANAGE+'proxy-test',{proxy:form.proxy,proxy_ref:transitOnly?null:resources.proxy_ref,proxy_fields:proxyParts,proxy_route:route,draft_env_id:form.env_id,
          expected_exit_ip:transitOnly?'':form.expected_exit_ip,ip_mode:form.ip_mode});
        if(Object.keys(result.field_errors||{}).length)throw Object.assign(new Error(result.error),{reply:result});
        setProxyResult({...result,transitOnly,formKey:transitOnly?null:proxyKey()});
      });
      const selectedNode=nodeLibrary?.nodes?.find(node=>node.id===proxyRoute.node_id);
      const nodeLabel=selectedNode?.name||proxyRoute.node_name||'请选择节点';
      const landingScheme=proxyParts.scheme||'http';
      const routeLabel=['此环境',...(proxyRoute.transit?[nodeLabel]:[]),...(proxyRoute.landing?[landingScheme.toUpperCase()+(proxyParts.host?' '+proxyParts.host:'')]:[]),
        ...(!proxyRoute.transit&&!proxyRoute.landing?[proxyRoute.unproxied==='system'?'系统代理':'直连']:[]),'网站'].join(' → ');

      const resourcePage=kind=>h('section',{className:'lm-enter bl-page-content'},
        libraryError&&h('p',{role:'alert',className:'lm-notice'},libraryError,btn('重试',()=>run('retry',loadLibrary))),
        library?.warning&&kind==='proxy'&&h('p',{className:'lm-notice'},library.warning),
        !library?!libraryError&&h('p',{role:'status',className:'lm-muted'},'正在读取本机资料…'):
        h(ResourceTable,{key:kind,kind,rows:resourceRows(kind),busy:!!busy,testing:profileTests,
          onAdd:()=>editResource(kind),onEdit:r=>editResource(kind,r),onTest:testProfile,
          onManage:r=>{setNotice('');setBinding({kind,id:r.library_id});},onDelete:r=>removeResource(kind,r)}));
      const resourceEditor=()=>{
        const {kind,row,value}=resourceEdit;
        const isAccount=kind==='account',label=resourceLabel(kind),title=(row?'编辑':'添加')+label;
        return h(WorkspaceDialog,{title,context:row?.bindings.length?'正在被 '+row.bindings.length+' 个环境使用':'保存后可在环境设置中选择',
          onClose:dismissResource,locked:!!busy,
          footer:h('div',{className:'lm-actions'},btn('取消',dismissResource),btn(row?'保存修改':'保存'+label,saveResource,true))},
          h('div',{className:'bl-edit'},
            row?.bindings.length>0&&h(BindingLabels,{bindings:row.bindings}),
            isAccount?h(AccountFields,{value,platforms,onChange:changeResource}):
              h(React.Fragment,null,h('label',{className:'lm-field'},h('span',null,'代理名称（选填）'),
                h('input',{name:'proxy.name','data-autofocus':true,autoComplete:'off',maxLength:120,
                  placeholder:'留空时使用代理地址或节点名称',value:value.name,onChange:e=>changeResource({...value,name:e.target.value})})),
                h(ProxyFields,{proxyParts:value.proxy_fields,proxyRoute:value.proxy_route,nodeLibrary,busy,
                  onChange:patch=>changeResource({...value,...patch}),standalone:true}),
                h('p',{className:'lm-muted'},'支持粘贴 IP:端口:用户:密码。仅保存配置，绑定或检测时才会启动所需的本地转发。')),
            notice&&h('div',{role:'alert',className:'lm-notice'},notice)));
      };
      const pickerDialog=()=>h(WorkspaceDialog,{title:'从'+resourceLabel(picker)+'库选择',
        context:'将添加到 '+(form.display_name||form.env_id)+'，保存环境后生效',locked:!!busy,onClose:()=>setPicker('')},
        h(ResourceTable,{kind:picker,rows:resourceRows(picker),busy:!!busy,
          selected:picker==='account'?[...accountRefs.filter(r=>findResource('account',r.library_id)?.revision===r.revision),
            ...boundAccounts].map(r=>r.library_id):[resources.proxy_ref?
              (chosenProxy?.revision===resources.proxy_ref.revision&&chosenProxy.library_id):linkedProxy?.library_id].filter(Boolean),
          onPick:row=>selectResource(picker,row)}));
      const pendingAccounts=()=>h('section',{className:'lm-section bl-pending'},
        h('div',{className:'lm-head'},h('h3',null,'平台账号'),h('div',{className:'lm-actions'},
          btn('从账号库选择',()=>openPicker('account')),btn('添加账号',()=>setDrafts(old=>[...old,freshAccount()]),true))),
        h('p',{className:'lm-muted'},'可同时添加多个账号。保存环境后，新账号也会加入账号库。'),
        libraryError&&h('p',{className:'lm-error'},libraryError),
        ...boundAccounts.map(row=>{
          const removing=detachRefs.some(b=>b.library_id===row.library_id);
          return h('div',{key:row.library_id,className:'bl-option'},h(ResourceName,{kind:'account',row}),
            h('small',null,removing?'保存后解绑':'已绑定'),btn(removing?'撤销解绑':'解绑',()=>patchResources({
              detach_accounts:removing?detachRefs.filter(b=>b.library_id!==row.library_id):[...detachRefs,resourceRef(row)]})));
        }),
        ...accountRefs.map(ref=>{
          const row=findResource('account',ref.library_id);
          return h('div',{key:ref.library_id,className:'bl-option'},
            row?h(ResourceName,{kind:'account',row}):h('span',null,library?'账号已移除，请重新选择':'正在读取账号…'),
            h('small',null,row&&row.revision!==ref.revision?'已更新，请重新选择':'待绑定'),
            btn('取消选择',()=>patchResources({approvals:(resources.approvals||[]).filter(t=>t!==ref.usage_token),account_refs:accountRefs.filter(r=>r.library_id!==ref.library_id)})));
        }),
        !boundAccounts.length&&!accountRefs.length&&!drafts.length&&h('div',{className:'bw-empty bl-empty'},
          h('span',null,glyph('person',27)),h('h3',null,'还没有添加账号'),h('p',null,'可以先保存环境，稍后再绑定。')),
        drafts.length>0&&accountEditor);
      const resetProxyChoice=mode=>{
        setForm(old=>({...old,resources:{...old.resources,proxy_ref:null,approvals:(old.resources?.approvals||[]).filter(t=>t!==old.resources?.proxy_ref?.usage_token)},
          ...(mode==='restore'?{proxy:initial.proxy,proxy_fields:initial.proxy_fields,proxy_route:initial.proxy_route}:
          {proxy:'direct',expected_exit_ip:'',proxy_fields:{scheme:'http',host:'',port:'',username:'',password:''},
           proxy_route:{transit:false,node_id:'',landing:mode==='manual',unproxied:'direct'}})}));
        setProxyResult(null);setErrors(old=>({...old,proxy:''}));
      };

      const subnav=(label,items,value,onChange)=>h('nav',{className:'lm-subnav','aria-label':label},...items.map(([key,title])=>h('button',{key,type:'button','aria-current':value===key?'page':undefined,onClick:()=>onChange(key)},title)));
      const editor=()=>h('form',{noValidate:true,autoComplete:'off',onSubmit:e=>{e.preventDefault();run('save',()=>save(false));},className:'lm-enter','data-editor-section':editorSection},
        subnav('环境设置分类',[['basic','基本信息'],['network','网络代理'],['browser','浏览器设置'],['accounts','平台账号']],editorSection,setEditorSection),
        conflict&&h('section',{className:'lm-notice'},h('h3',null,'此环境已在其他页面更新'),h('p',null,'当前输入保留。请比较双方修改后选择：'),h('dl',null,...CONFIG_FIELDS.filter(k=>form[k]!==conflict[k]).flatMap(k=>[h('dt',{key:k},LABELS[k]),h('dd',{key:k+'v'},'本次：'+(form[k]||'空')+'；最新：'+(conflict[k]||'空'))])),btn('保留我的修改，合并最新配置',()=>{const merged={...configOf(conflict),resources:form.resources,revision:conflict.revision};for(const k of CONFIG_FIELDS)if(!same(form[k],initial[k]))merged[k]=form[k];if(['proxy','proxy_fields','proxy_route'].some(k=>!same(form[k],initial[k]))){Object.assign(merged,{proxy:form.proxy,proxy_fields:form.proxy_fields,proxy_route:form.proxy_route});}setInitial(conflict);setForm(merged);setProxyResult(null);setConflict(null);}),btn('使用最新配置',()=>{setForm({...configOf(conflict),revision:conflict.revision});setInitial(conflict);setProxyResult(null);setConflict(null);})),
        editorSection==='basic'&&h('section',{className:'lm-section bw-basic'},
          h('h3',null,'基本信息'),
          h('div',{className:'lm-grid'},input('display_name','环境名称 *'),
            h('label',{className:'lm-field'},h('span',null,'所属分组'),
              h(WorkspaceSelect,{name:'group','aria-label':'所属分组',allowCreate:true,value:form.group||'',disabled:!!busy,
                onChange:e=>setForm({...form,group:e.target.value})},
                ...groupOptions.map(([key,name])=>h('option',{key,value:key},name))),
              errors.group&&h('small',{role:'alert',className:'lm-error'},errors.group)),
            input('tags','标签（逗号分隔）',true),input('notes','备注',true)),
          h('div',{className:'bw-config-summary'},
            h('p',{className:'lm-muted','data-env-id':form.env_id},'环境编号：'+form.env_id),
            h('label',{className:'lm-check'},h('input',{type:'checkbox',checked:!!form.allow_duplicate_name,
              onChange:e=>setForm({...form,allow_duplicate_name:e.target.checked})}),'允许与其他环境同名'))),
        editorSection==='network'&&h('section',{className:'lm-section','aria-label':'网络代理配置'},
          h('div',{className:'lm-head lm-section-header'},h('h3',null,'连接路径'),h('div',{className:'lm-actions'},
            btn('节点库',()=>setNodeDialog(true)),btn('从代理库选择',()=>openPicker('proxy')),
            btn('添加代理',()=>resetProxyChoice('manual'),true))),
          resources.proxy_ref?h('div',{className:'bl-option'},
            chosenProxy?h(ResourceName,{kind:'proxy',row:chosenProxy}):h('strong',null,library?'代理已移除，请重新选择':'正在读取代理…'),
            h('small',null,chosenProxy&&chosenProxy.revision!==resources.proxy_ref.revision?'已更新，请重新选择':'待绑定'),
            btn('取消选择',()=>resetProxyChoice('restore')),btn('改为直连',()=>resetProxyChoice('direct'))):
            h('p',{className:'lm-muted'},linkedProxy&&same(form.proxy_fields,initial?.proxy_fields)&&same(form.proxy_route,initial?.proxy_route)?
              '当前绑定 '+linkedProxy.name+'，在这里更换只会影响此环境。':'可直接填写代理，保存环境后自动加入代理库。'),
          h('p',{className:'lm-route'},routeLabel),
          !resources.proxy_ref&&h(ProxyFields,{proxyParts,proxyRoute,nodeLibrary,busy,errors,onChange:updateProxyFields}),
          h('h3',{className:'lm-section-label'},'出口检测'),
          (proxyRoute.transit||proxyRoute.landing)&&h('div',{className:'lm-grid'},input('expected_exit_ip','预期出口 IP（选填）'),
            h('label',{className:'lm-field'},h('span',null,'出口 IP 模式'),h(WorkspaceSelect,{value:form.ip_mode||'static',onChange:e=>{setForm({...form,ip_mode:e.target.value});setProxyResult(null);}},h('option',{value:'static'},'静态'),h('option',{value:'dynamic'},'动态')))),
          h('div',{className:'lm-actions'},btn('测试完整链路',()=>testRoute(false),false,!proxyRoute.transit&&!proxyRoute.landing),
            proxyRoute.transit&&proxyRoute.landing&&btn('测试中转',()=>testRoute(true))),
          proxyResult&&h('p',{role:'status'},(proxyResult.transitOnly?'中转出口：':'最终出口：')+(proxyResult.exit_ip||proxyResult.error)+
            (proxyResult.exit_ip?' · '+(proxyResult.ok?'通过':proxyResult.error||'失败')+' · '+(proxyResult.latency_ms??'—')+' ms · '+[proxyResult.city,proxyResult.region,proxyResult.country].filter(Boolean).join('、'):''))),
        editorSection==='browser'&&h('section',{className:'lm-section'},h('h3',null,'浏览器设置'),h('div',{className:'lm-grid'},input('start_url','首次打开页面'),input('homepage','新标签页地址'),input('locale','区域语言，例如 zh-CN'),input('accept_languages','网页请求语言，例如 zh-CN,zh'),input('fingerprint_seed','指纹种子（默认自动生成）')),h('p',{className:'lm-muted'},'每个环境使用独立、固定的 BlueBean UA 标识，网站可据此识别同一环境。更改区域、语言或指纹种子后需重启浏览器。网站登录数据会保留。'),editing?btn('查看当前指纹信息',()=>viewFingerprintFromEditor(form)):h('p',{className:'lm-muted'},'保存环境后，可在环境详情中查看完整指纹信息。')),
        editorSection==='accounts'&&pendingAccounts(),
        h('footer',{className:'lm-savebar lm-footer'},h('small',null,'草稿自动加密保存在本机'),h('div',{className:'lm-actions'},btn('稍后继续',()=>goto('envs')),h('button',{type:'submit',className:'lm-primary',disabled:!!busy||!!conflict||editing&&same(configOf(form),configOf(initial))&&!drafts.length&&!resourceChanges},'保存环境'),btn('保存并打开',()=>run('save',()=>save(true)),false,!!conflict))));
      const manageEnvironment=env=>{rememberScroll();setAccountDetail('');setDetailSection('overview');setEnvDetail(env.env_id);setTab('envs');setResults([]);};
      const selectedEnvironment=state.envs.find(e=>e.env_id===envDetail);
      const fingerprintEnvironment=state.envs.find(e=>e.env_id===fingerprintEnv);
      const fingerprintText=value=>{
        if(value===null||value===undefined||value==='')return '—';
        if(Array.isArray(value))return value.length?value.join(', '):'—';
        if(typeof value==='object')return Object.entries(value).filter(([,v])=>v!==null&&v!==undefined&&v!=='').map(([k,v])=>k.replace(/_/g,' ')+' '+(Array.isArray(v)?v.join(', '):v)).join(' · ')||'—';
        return String(value);
      };
      const fingerprintBlock=(title,rows)=>h('section',{className:'lm-section lm-fingerprint-block'},h('h3',null,title),h('dl',null,...rows.flatMap(([label,value])=>[h('dt',{key:label},label),h('dd',{key:label+'-value'},React.isValidElement(value)?value:fingerprintText(value))])));
      const fingerprintPage=()=>fingerprintEnvironment?h('section',{className:'lm-enter lm-fingerprint-page','data-fingerprint-environment':fingerprintEnvironment.env_id},
        h('div',{className:'lm-head'},h('div',null,h('h3',{className:'lm-icon-title'},environmentIcon(20),fingerprintEnvironment.display_name),h('p',{className:'lm-muted'},(fingerprintEnvironment.display_name===fingerprintEnvironment.env_id?'':fingerprintEnvironment.env_id+' · ')+(fingerprintData?.source==='runtime'?'实时值':'配置值'))),btn('刷新指纹',()=>openFingerprint(fingerprintEnvironment),true)),
        !fingerprintData&&h('div',{className:'lm-notice'},'正在读取此环境的指纹信息…'),
        fingerprintData&&h(React.Fragment,null,
          h('div',{className:'lm-fingerprint-summary'},h('strong',null,fingerprintData.runtime?.available?'实时运行值':'配置推算值'),h('span',null,fingerprintData.runtime?.note),h('small',null,'读取时间：'+dateLabel(fingerprintData.updated_at))),
          h('p',{className:'lm-muted'},'UA 末尾的 BlueBean 标识按环境分配，重启后保留。它会提高网站识别同一环境的能力。'),
          fingerprintBlock('浏览器与系统',[['产品',fingerprintData.browser?.product],['内核',fingerprintData.browser?.kernel],['内核版本',fingerprintData.browser?.kernel_version],['User-Agent',h(WindowsUserAgent,{key:fingerprintEnv,value:fingerprintData.browser?.user_agent})],['平台',fingerprintData.browser?.platform],['操作系统',fingerprintData.browser?.os],['架构',fingerprintData.browser?.architecture],['自动化标记',fingerprintData.browser?.webdriver?'存在':'未检测到'],['触控点数',fingerprintData.browser?.max_touch_points]]),
          fingerprintBlock('设备与窗口',[['CPU 逻辑核心',fingerprintData.device?.hardware_concurrency],['设备内存',fingerprintData.device?.device_memory_gb&&fingerprintData.device.device_memory_gb+' GB'],['屏幕',fingerprintData.device?.screen],['窗口',fingerprintData.device?.window]]),
          fingerprintBlock('语言与时区',[['区域语言',fingerprintData.language?.locale],['请求语言',fingerprintData.language?.accept_languages],['navigator.language',fingerprintData.language?.navigator_language],['navigator.languages',fingerprintData.language?.navigator_languages],['Intl 区域',fingerprintData.language?.intl_locale],['时区',fingerprintData.language?.timezone]]),
          fingerprintBlock('图形与硬件',[['WebGL 厂商',fingerprintData.graphics?.vendor],['WebGL 渲染器',fingerprintData.graphics?.renderer],['WebGL 版本',fingerprintData.graphics?.version],['硬件档位',fingerprintData.graphics?.hardware_tier]]),
          fingerprintBlock('网络落地',[['出口 IP',fingerprintData.location?.exit_ip],['预期出口 IP',fingerprintData.location?.expected_exit_ip],['国家',fingerprintData.location?.country],['地区',fingerprintData.location?.region],['城市',fingerprintData.location?.city],['时区',fingerprintData.location?.timezone],['运营商',fingerprintData.location?.org],['延迟',fingerprintData.location?.latency_ms==null?'—':fingerprintData.location.latency_ms+' ms'],['检测状态',fingerprintData.location?.status]]),
          fingerprintBlock('字体',[['字体来源',fingerprintData.fonts?.mode==='configured'?'配置策略':'运行时网页可见字体'],['已探测字体',fingerprintData.fonts?.detected],['探测范围',fingerprintData.fonts?.tested],['探测数量',fingerprintData.fonts?.count],['说明',fingerprintData.fonts?.note||'仅探测常用字体，不读取字体文件或网站数据']]),
          h('p',{className:'lm-muted lm-fingerprint-privacy'},fingerprintData.privacy?.note+'。实时值仅在环境运行并成功连接页面时显示。')))
        :h('p',{className:'lm-empty'},'此环境已移出列表，请返回重新选择。');
      const restartEnvironment=env=>run('restart',async()=>{
        const reply=await request('restart-environment',{env_id:env.env_id});setNotice(reply.message);await refresh();
      });
      const networkOverview=env=>{
        const route=env.proxy_route||{};
        const connection=[env.display_name, ...(route.transit?[route.node_name||'中转节点']:[]),
          ...(route.landing?[env.proxy_fields?.host||'落地代理']:[]),
          ...(!route.transit&&!route.landing?[env.proxy==='system'?'跟随系统':env.proxy&&env.proxy!=='direct'?'代理':'直接连接']:[]),'网站'];
        return h('section',{className:'lm-section lm-network-overview'},
          h('div',{className:'lm-head lm-section-header'},h('h3',null,'连接路径'),btn('修改代理设置',()=>begin(env,false,'network'),true)),
          h('p',{className:'lm-route'},...connection.map((name,index)=>h('span',{key:index},name))),
          h('div',{className:'lm-grid'},
            h('section',{className:'lm-surface'},h('h3',null,'环境启动检测'),h('p',{className:'lm-muted'},'打开环境时，在浏览器的启动检测界面查看实际出口。')),
            h('section',{className:'lm-surface'},h('h3',null,'手动代理检测'),h('p',null,status(env)),
              env.proxy_test?.exit_ip&&h('small',null,env.proxy_test.exit_ip+' · '+dateLabel(env.proxy_test.at)),
              h('div',{className:'lm-actions'},btn('立即检测',()=>startJob([env.env_id]),false,!env.proxy||['direct','system'].includes(env.proxy))))));
      };
      const infoBlock=(title,fields)=>h('section',{className:'bw-overview-block'},h('h3',null,title),
        h('dl',null,...fields.flatMap(([label,text])=>[h('dt',{key:label},label),h('dd',{key:label+'-value'},text||'—')])));
      const overview=e=>h('div',{className:'bw-overview'},
        infoBlock('环境信息',[
          ['所属分组',tree.path(e.group)],['标签',e.tags||'未设置'],['创建时间',dateLabel(e.created_at)],
          ['最近使用',dateLabel(e.last_used_at)],['备注',e.notes||'暂无备注']]),
        infoBlock('浏览器与连接',[
          ['平台账号',(e.account_count||0)+' 个'],['区域语言',e.locale||'跟随浏览器'],
          ['代理连接',proxyLabel(e)],
          ['代理检测',status(e)],['配置状态',e.proxy_restart_pending?'待重启此环境':e.restart_pending?'待重启蓝豆浏览器':'配置已保存']]));
      const environmentPage=()=>selectedEnvironment?h('section',{className:'lm-enter','data-environment-detail':selectedEnvironment.env_id},
        subnav('环境详情分类',[['overview','概览'],['accounts','账号'],['network','网络'],['browser','浏览器与指纹']],detailSection,next=>{
          if(next===detailSection)return;
          rememberScroll();setDetailSection(next);setResults([]);setNotice('');
          if(next==='accounts'&&focusEnv!==selectedEnvironment.env_id){setAccounts([]);setFocusEnv(selectedEnvironment.env_id);}
        }),
        detailSection==='overview'&&h(React.Fragment,null,
          overview(selectedEnvironment),
          selectedEnvironment.proxy_restart_pending&&btn(selectedEnvironment.proxy_restarting?'正在重启此环境':'重启此环境并重新检测',()=>restartEnvironment(selectedEnvironment),true,selectedEnvironment.proxy_restarting),
          h('div',{className:'lm-destinations'},
            destination('环境设置','名称、分组、标签和备注',()=>begin(selectedEnvironment)),
            destination('网络代理','设置中转节点和落地代理',()=>begin(selectedEnvironment,false,'network')),
            destination('浏览器设置','起始页、语言和指纹种子',()=>begin(selectedEnvironment,false,'browser')))),
        detailSection==='accounts'&&(focusEnv===selectedEnvironment.env_id?accountPage(true):h('p',{className:'lm-muted'},'正在读取账号…')),
        detailSection==='network'&&networkOverview(selectedEnvironment),
        detailSection==='browser'&&h('div',{className:'lm-destinations'},
          destination('浏览器设置','起始页、区域、语言与指纹种子',()=>begin(selectedEnvironment,false,'browser')),
          destination('指纹信息','设备、语言、字体与网络落地',()=>openFingerprint(selectedEnvironment))))
        :h('p',{className:'lm-empty'},'此环境已移出列表，请返回重新选择。');
      const selectedEnvironmentMenu=env=>h(WorkspaceMenu,{label:'更多环境操作'},
        btn('历史版本',()=>run('history',async()=>setVersions({env,items:(await request('history',{env_id:env.env_id})).versions}))),
        btn('复制配置',()=>begin(env,true)),
        btn('移出列表，保留网站数据',()=>run('remove',async()=>{
          if(!await confirmInApp('账号和网站数据会留在本机。可以从配置备份找回此环境。','移出「'+env.display_name+'」？','移出列表'))return;
          await request('remove',{env_id:env.env_id,revision:env.revision});
          setSelected(old=>old.filter(id=>id!==env.env_id));setEnvDetail('');await refresh();setNotice('已移出列表，账号及网站数据保留');
        }),false,env.env_id===actualActive||running(env)));
      const destination=(title,description,fn)=>h('button',{type:'button',className:'lm-destination','aria-label':title,onClick:()=>{rememberScroll();fn();},disabled:!!busy},h('span',null,h('strong',null,title),h('small',null,description)),h('span',{'aria-hidden':true},'›'));
      const openEnvironment=e=>run('open',async()=>{
        const result=await request('open',{env_id:e.env_id});
        returnToBrowser(e.env_id,result.session_env_id||e.selected_account_session);
      });
      const iconButton=(icon,label,action,disabled=false,extra='')=>h('button',{type:'button',
        className:'bw-icon '+extra,'aria-label':label,'data-tip':label,disabled:!!busy||disabled,onClick:action},glyph(icon));
      const groupItem=(key,level=1)=>{
        const children=tree.children.get(key)||[],open=!collapsed.includes(key);
        const siblings=tree.children.get(tree.parents.get(key))||tree.roots;
        const index=siblings.indexOf(key),name=tree.label(key),count=counts.byGroup.get(key)||0;
        return h(React.Fragment,{key},
          h('div',{className:'bw-branch','data-group-name':key,'data-depth':level,'data-active':activeGroup===key,...dropProps(key)},
            children.length>0?h('button',{type:'button',className:'bw-twisty','aria-label':(open?'收起':'展开')+name,'aria-expanded':open,
              disabled:!!busy,onClick:()=>toggleGroup(key)},glyph(open?'down':'arrow',14)):h('span',{className:'bw-twisty'}),
            h('button',{type:'button',className:'bw-group-label','aria-current':activeGroup===key?'page':undefined,
              onClick:()=>changeScope('all',key),'aria-label':tree.path(key),'data-tip':tree.path(key)},
              glyph('folder',17),h('span',null,name),h('small',null,count)),
            h(WorkspaceMenu,{label:'管理分组 · '+tree.path(key)},
              level===1&&btn('新建二级分组',()=>newGroup(key)),
              btn('编辑分组',()=>setGroupDialog({key,name,parent:tree.parents.get(key)||''})),
              btn('上移分组',()=>moveGroup(key,-1),false,index===0),
              btn('下移分组',()=>moveGroup(key,1),false,index===siblings.length-1),
              btn(count||children.length?'仅可删除空分组':'删除分组',()=>removeGroup(key),false,count>0||children.length>0))),
          open&&children.length>0&&h('div',{className:'bw-children'},...children.map(child=>groupItem(child,2))));
      };
      const sidebar=()=>h('aside',{className:'bw-sidebar','aria-label':'分组列表'},
        h('nav',{'aria-label':'环境范围',className:'bw-scopes'},
          ...[['all','grid','全部环境',state.envs.length],['running','play','运行中',counts.live],
            ['ungrouped','inbox','未分组',counts.byGroup.get('')||0]].map(([key,icon,label,count])=>
            h('button',{type:'button',key,'aria-label':label,'aria-current':!activeGroup&&scope===key?'page':undefined,
              onClick:()=>changeScope(key),...(key==='ungrouped'?dropProps(''):{})},
              glyph(icon,18),h('span',null,label),h('small',null,count)))),
        h('div',{className:'bw-groups-label'},h('strong',null,'分组'),
          iconButton('plus','新建分组',()=>newGroup()),
          h(WorkspaceMenu,{label:'分组管理'},btn('新建一级分组',()=>newGroup()),
            btn('全部展开',()=>run('expand-groups',()=>persistLayout({collapsed:[]})),false,!collapsed.length),
            btn('全部折叠',()=>run('fold-groups',()=>persistLayout({collapsed:tree.roots})),false,!tree.parents.size))),
        h('div',{className:'bw-tree'},...tree.roots.map(key=>groupItem(key)),
          !groups.length&&h('button',{type:'button',className:'bw-first-group',onClick:()=>newGroup()},glyph('addFolder',17),'新建分组')),
        h('div',{className:'bw-connection','data-ready':runtime.live_status==='ready'},h('i'),
          runtime.live_status==='ready'?'浏览器已连接':runtime.live_status==='offline'?'浏览器未连接':'正在连接浏览器'));
      const closeButton=(e,compact=false)=>running(e)&&h('button',{type:'button',className:compact?'bw-power':'bw-close-env',
        'aria-label':'关闭环境 '+e.display_name,'data-tip':'关闭环境，保留账号和网站数据',
        disabled:!!busy,onClick:()=>requestClose([e])},glyph('power',15),h('span',null,compact?'关闭':'关闭环境'));
      const renderEnvironmentRow=e=>{
        const active=e.env_id===actualActive;
        const proxy=proxyLabel(e);
        // An active environment may be displaying one of its account sessions.
        const action=active?'回到网页':running(e)?'切换':'打开';
        return h('article',{key:e.env_id,className:'lm-row bw-line','data-active':active,'data-env':e.env_id,...dropProps(e.group||'',e.env_id),
          onDoubleClick:event=>{if(!event.target.closest('button,input'))openEnvironment(e);}},
          h('span',{className:'bw-row-choice'},
            h('input',{type:'checkbox','aria-label':'选择 '+e.display_name,checked:chosen.has(e.env_id),
              onChange:event=>setSelected(old=>event.target.checked?[...old,e.env_id]:old.filter(id=>id!==e.env_id))}),
            h('button',{type:'button',className:'bw-icon bw-grip',disabled:!!busy,draggable:!busy,'aria-label':'移动 '+e.display_name,
              'data-tip':'拖动排序或点击移动到分组',onClick:()=>setGroupDialog({id:e.env_id,name:e.group||''}),
              onDragStart:event=>{
                if(gate.current){event.preventDefault();return;}
                const source=event.currentTarget.closest('.lm-row');
                clearEnvironmentDrag();
                environmentDrag.current={id:e.env_id,group:e.group||'',source,target:null};
                source.dataset.dragging='true';
                event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',e.env_id);
              },onDragEnd:clearEnvironmentDrag},glyph('grip',14))),
          h('div',{className:'bw-identity'},
            h('div',{className:'bw-row-title'},
              h('button',{type:'button',className:'bw-env-name','data-tip':e.display_name,disabled:!!busy,onClick:()=>manageEnvironment(e)},e.display_name),
              active&&h('span',{className:'lan-current-badge bw-current'},'当前')),
            h('small',{'data-tip':e.env_id},e.display_name===e.env_id?(e.account_count||0)+' 个账号':e.env_id+(e.account_count?' · '+e.account_count+' 个账号':''))),
          h('button',{type:'button',className:'bw-group-cell','aria-label':'调整分组 '+e.display_name,
            'data-tip':tree.path(e.group),onClick:()=>setGroupDialog({id:e.env_id,name:e.group||''})},tree.path(e.group)),
          h('span',{className:'bw-proxy-cell','data-tip':proxy+' · '+status(e)},proxy),
          h('div',{className:'bw-row-state'},h(RuntimeIndicator,{status:runtime.states[e.env_id]}),
            (e.restart_pending||e.proxy_restarting)&&h('small',null,e.proxy_restarting?'正在重启':'待重启')),
          h('div',{className:'bw-row-actions'},
            iconButton('edit','编辑 '+e.display_name,()=>begin(e)),
            h('button',{type:'button',className:'bw-open','aria-label':action+' '+e.display_name,disabled:!!busy,onClick:()=>openEnvironment(e)},action),
            closeButton(e,true)));
      };
      const envList=()=>h('section',{className:'bw-catalog','aria-label':'环境列表'},
        h('header',{className:'bw-list-head'},
          iconButton('panel',sidebarHidden?'显示分组':'隐藏分组',()=>setSidebarHidden(!sidebarHidden),false,'bw-show-groups'),
          h('div',{className:'bw-section-title'},activeGroup&&tree.parents.has(activeGroup)&&
            h('button',{type:'button',className:'bw-parent',onClick:()=>changeScope('all',tree.parents.get(activeGroup))},
              h('span',null,tree.label(tree.parents.get(activeGroup))),glyph('arrow',14)),
            h('h2',{'data-tip':sectionLabel},sectionLabel),h('small',null,shown.length)),
          h('div',{className:'bw-head-actions'},
            h('button',{type:'button',disabled:!!busy,onClick:()=>goto('imports'),'aria-label':'批量新建 / 导入'},glyph('upload',16),h('span',null,'批量导入')),
            h('button',{type:'button',className:'lm-primary',disabled:!!busy,onClick:beginNewEnvironment},glyph('plus',17),'新建环境'))),
        h('div',{className:'bw-tools'},
          h('label',{className:'bw-search'},glyph('search',18),h('input',{type:'search','aria-label':'搜索环境',value:query,
            spellCheck:false,placeholder:'搜索名称、编号、账号或备注',onChange:e=>updateView({query:e.target.value})}),
            query?iconButton('close','清空搜索',()=>updateView({query:''})):h('kbd',null,'Ctrl K')),
          h('button',{type:'button','aria-expanded':more,'aria-controls':'lm-env-filters',
            'data-selected':!!(proxyFilter||accountFilter),onClick:()=>setMore(!more)},glyph('filter',16),'筛选'),
          h(WorkspaceSelect,{'aria-label':'排序',value:sort,onChange:e=>updateView({sort:e.target.value}),icon:'sort'},
            ...[['running','运行优先'],['manual','手动排序'],['recent','最近使用'],['updated','最近编辑'],['name','名称排序']].map(([key,label])=>h('option',{key,value:key},label))),
          iconButton('refresh','刷新环境',()=>run('refresh',async()=>{runtimeStatus.invalidate();await refresh(true);}))),
        more&&h('div',{id:'lm-env-filters',className:'bw-filters'},
          select('代理检测',proxyFilter,v=>updateView({proxy:v}),[['','全部'],['failed','检测异常'],['untested','未检测或已过期']]),
          select('账号资料',accountFilter,v=>updateView({account:v}),[['','全部'],['yes','已保存账号'],['no','尚未添加账号']]),
          btn('清除筛选',()=>updateView({query:'',proxy:'',account:''}))),
        selected.length>0&&h('section',{className:'bw-selection','aria-label':'已选环境'},
          h('strong',null,'已选 '+selected.length+' 个'),
          selected.some(id=>!visible.some(row=>row.env_id===id))&&h('small',null,'含本页之外的环境'),
          h('div',{className:'lm-actions'},
            selectedLive.length>0&&btn('关闭所选运行环境 ('+selectedLive.length+')',()=>requestClose(selectedLive)),
            btn('批量操作',()=>{setResults([]);setBulkGroup(activeGroup);setBulkDialog(true);}),
            btn('全选结果',()=>setSelected(shown.map(e=>e.env_id)),false,!shown.length),btn('取消选择',()=>setSelected([])))),
        h('div',{className:'bw-table'},
          !!shown.length&&h('div',{className:'bw-line bw-table-head'},
            h('input',{type:'checkbox','aria-label':'选择本页',disabled:!visible.length,
              ref:el=>{if(el)el.indeterminate=!el.checked&&visible.some(row=>chosen.has(row.env_id));},
              checked:visible.length>0&&visible.every(e=>chosen.has(e.env_id)),
              onChange:e=>setSelected(old=>e.target.checked?[...new Set([...old,...visible.map(e=>e.env_id)])]:old.filter(id=>!visible.some(e=>e.env_id===id)))}),
            h('span',null,'环境名称'),h('span',{className:'bw-group-cell'},'分组'),h('span',{className:'bw-proxy-cell'},'代理'),
            h('span',{className:'bw-row-state'},'运行状态'),h('span',{className:'bw-action-label'},'操作')),
          ...visible.map(renderEnvironmentRow),
          !visible.length&&h('div',{className:'bw-empty'},
            h('span',null,glyph(filtering?'search':scope==='running'?'play':activeGroup?'folder':'grid',30)),
            h('h3',null,state.loading?'正在读取环境':state.error?'环境列表暂不可用':filtering?'没有匹配的环境':scope==='running'?'暂无运行中的环境':activeGroup?'分组中还没有环境':scope==='ungrouped'?'没有未分组的环境':'创建你的第一个环境'),
            !state.loading&&h('p',null,filtering?'请尝试其他关键词或清除筛选。':activeGroup?'在这里新建环境，或将其他环境拖到左侧分组。':scope!=='all'?'从全部环境中选择需要的环境。':'每个环境独立保存网站登录状态和浏览数据。'),
            !state.loading&&(state.error?btn('重新连接',()=>run('refresh',()=>refresh(true))):filtering?
              btn('清除筛选',()=>updateView({query:'',proxy:'',account:''})):scope!=='all'?btn('查看全部环境',()=>changeScope()):
              !state.envs.length?btn('新建环境',beginNewEnvironment,true):btn('查看全部环境',()=>changeScope())))),
        shown.length>0&&h('footer',{className:'bw-pagination'},
          h('small',null,'共 '+shown.length+' 个环境'),select('每页',String(size),v=>{setSize(Number(v));setPage(0);},
            [['25','25 个'],['50','50 个'],['100','100 个']]),
          h('div',{className:'lm-actions'},btn('上一页',()=>setPage(actualPage-1),false,actualPage===0),
            h('span',null,(actualPage+1)+' / '+pageCount),btn('下一页',()=>setPage(actualPage+1),false,actualPage+1>=pageCount))));
      const beginAccount=a=>{setAccountDetail('');setAccountEditing(true);setDrafts(old=>a?(old.some(d=>d.account_id===a.account_id)?old:[...old,{...a,client_id:a.account_id,password:'',otp_secret:''}]):[...old,freshAccount()]);};
      const closeAccountEditor=()=>run('account-draft',async()=>{await flushDraft();setAccountEditing(false);setSavedDraft(draftValue());});
      const accountPage=(embedded=false)=>h('section',{className:'lm-enter lm-account-page'},
        !embedded&&state.envs.length>0&&h('div',{className:'bw-account-context'},envPicker,
          current&&h(React.Fragment,null,
            h(RuntimeIndicator,{status:runtime.states[current.env_id]}),
            btn('环境详情',()=>{rememberScroll();setTab('envs');manageEnvironment(current);},false,!!drafts.length),
            closeButton(current))),
        current&&h('div',{className:'lm-head'},h('p',{className:'lm-muted'},'每个账号独立保存登录资料和网站会话。'),
          h('div',{className:'lm-actions'},btn('从账号库选择',()=>begin(current,false,'accounts')),btn('＋ 添加账号',()=>beginAccount(),true))),
        !accountEditing&&drafts.length>0&&h('div',{className:'lm-notice'},'有 '+drafts.length+' 条账号尚未保存',btn('继续编辑账号',()=>setAccountEditing(true))),
        ...accounts.map(a=>h('article',{key:a.account_id,className:'lm-account-card','data-account':a.account_id},h('div',{className:'lm-head'},h('div',null,h('strong',{className:'lm-icon-title'},platformIcon(a,20),a.platform+' · '+(a.username||a.login)),h('small',{className:'lm-account-login-row'},h('span',{className:'lm-account-login-value'},a.login+(a.site?' · '+a.site:'')),h('button',{type:'button',className:'lm-copy-login','aria-label':'复制 '+a.platform+' 登录账号',onClick:()=>run('copy-login',async()=>{await copyLocalCredential(a.login);setNotice('登录账号已复制');})},'复制'))),h('span',{className:'lm-badge'},accountStatus[a.status]||'登录状态待检查')),h('p',{className:'lm-muted'},a.label||a.url||'旧版账号：请补充网站地址'),h('div',{className:'lm-actions'},btn('打开账号网站',()=>accountAction(a,'open'),true),btn('账号详情',()=>{setAccountDetail(a.account_id);})))),
        !accounts.length&&!drafts.length&&h('div',{className:'bw-empty bw-account-empty'},
          h('span',null,glyph('person',28)),h('h3',null,current?'此环境还没有账号':'先创建一个环境'),
          h('p',null,current?'选择平台后，可以连续添加多个账号。':'账号会保存在所选环境中。')));
      const activeAccount=accounts.find(a=>a.account_id===accountDetail);
      const accountDetails=()=>activeAccount&&h(WorkspaceDialog,{title:'账号详情',context:'所属环境：'+(current?.display_name||focusEnv)+' · '+focusEnv,onClose:()=>{setAccountDetail('');},locked:!!busy,footer:h('div',{className:'lm-actions'},btn('编辑账号资料',()=>run('edit-account',async()=>{const r=await loadLibrary();const row=r.accounts.find(a=>a.library_id===activeAccount.library_id);if(!row)throw Error('账号已移除，请刷新');editResource('account',row);}),true))},
        h('h3',{className:'lm-icon-title'},platformIcon(activeAccount,20),activeAccount.platform+' · '+(activeAccount.username||activeAccount.login)),h('dl',null,h('dt',null,'登录账号'),h('dd',{className:'lm-login-detail'},h('span',{className:'lm-login-value'},activeAccount.login),h('button',{type:'button',className:'lm-copy-login',onClick:()=>run('copy-login',async()=>{await copyLocalCredential(activeAccount.login);setNotice('登录账号已复制');})},'复制')),h('dt',null,'网站'),h('dd',null,activeAccount.url||'尚未设置'),h('dt',null,'备注'),h('dd',null,activeAccount.label||'—'),h('dt',null,'登录状态'),h('dd',null,accountStatus[activeAccount.status]||'待检查')),
        notice&&h('p',{role:'status',className:'lm-notice'},notice),h('section',{className:'lm-section'},h('h3',null,'登录操作'),h('label',{className:'lm-field'},h('span',null,'本次验证码'),h('input',{type:'text',inputMode:'numeric',autoComplete:'one-time-code',value:manualCodes[activeAccount.account_id]||'',placeholder:'需要时填写，不长期保存',onChange:e=>setManualCodes({...manualCodes,[activeAccount.account_id]:e.target.value})})),h('div',{className:'lm-actions'},btn('填入登录资料',()=>accountAction(activeAccount,'fill')),btn('检查登录状态',()=>accountAction(activeAccount,'check')),btn('我已确认登录',()=>run('confirm-login',async()=>{if(!await confirmInApp('请在网站确认显示的账号正确且已登录，再记录此状态。'))return;const r=await request('accounts',{env_id:focusEnv,account_id:activeAccount.account_id,action:'confirm'});setNotice(r.message);await loadAccounts(focusEnv);}),false,activeAccount.status==='user_confirmed'))),
        h(AccountCredentials,{key:focusEnv+':'+activeAccount.account_id+':'+activeAccount.revision,account:activeAccount,envId:focusEnv}),
        h('div',{className:'lm-actions'},btn('从此环境解绑',()=>{
          const row=findResource('account',activeAccount.library_id);
          if(row)unbindResource('account',row,current);else setNotice('资料库正在更新，请刷新后重试');
        })));
      const jobTitle=job?({running:'检测中',cancelling:'取消中',complete:'检测完成',cancelled:'已取消',interrupted:'检测中断'}[job.status]||job.status)+' · '+job.done+'/'+job.total:'';
      const [proxyQuery,setProxyQuery]=React.useState('');
      const proxyPage=()=>{
        const needle=proxyQuery.toLowerCase().trim();
        const routes=state.envs.filter(canTestProxy);
        const rows=needle?state.envs.filter(e=>[e.display_name,e.env_id,tree.path(e.group),proxyLabel(e)]
          .some(part=>part?.toLowerCase().includes(needle))):state.envs;
        const busyJob=['running','cancelling'].includes(job?.status);
        return h('section',{className:'lm-enter bw-network'},
          h('div',{className:'lm-head bw-network-head'},
            h('p',{className:'lm-muted'},'按出口 IP 估算位置和时区，检测结果保留 15 分钟后标为历史。'),
            h('div',{className:'lm-actions'},!proxyDetail&&btn('节点库',()=>setNodeDialog(true)),
              btn('测试全部代理',()=>startJob(routes.map(e=>e.env_id)),true,!routes.length||busyJob))),
          // The current inspection remains visible when filtering the list.
          // Its scope is the original set of environment IDs.
        job&&h('section',{className:'lm-section'},h('h3',null,jobTitle),h('progress',{className:'lm-progress',value:job.done,max:job.total}),
          !proxyDetail&&btn('查看检测结果',()=>setProxyDetail(true)),
          proxyDetail&&h(React.Fragment,null,h('p',{className:'lm-muted'},'操作范围：'+job.env_ids.join('、')),h('div',{className:'lm-actions'},['running','cancelling'].includes(job.status)&&btn('取消后续检测',()=>run('cancel',async()=>setJob((await request('proxy-job',{action:'cancel',job_id:job.id})).job))),btn(jobFilter?'显示全部':'只看异常',()=>setJobFilter(!jobFilter)),!['running','cancelling'].includes(job.status)&&btn('只重测异常',()=>startJob(job.results.filter(r=>['failed','mismatch'].includes(r.status)).map(r=>r.env_id)),false,!job.results.some(r=>['failed','mismatch'].includes(r.status)))),
            ...job.results.filter(r=>!jobFilter||['failed','mismatch'].includes(r.status)).map(r=>h('div',{className:'lm-result',key:r.env_id},h('strong',null,state.envs.find(e=>e.env_id===r.env_id)?.display_name||r.env_id),' · ',r.status==='success'?'通过':r.status==='mismatch'?'出口不符':r.error||r.status,
              r.exit_ip&&h('small',{className:'lm-proxy-facts'},'出口 IP '+r.exit_ip+' · 延迟 '+(r.latency_ms==null?'—':r.latency_ms+' ms')+' · '+[r.city,r.region,r.country].filter(Boolean).join('、')+' · '+(r.timezone||'时区未知')+' · '+(r.org||r.asn||'运营商未知')+(r.geo_error?' · '+r.geo_error:'')),btn('修改设置',()=>begin(state.envs.find(e=>e.env_id===r.env_id),false,'network')))))),
          !proxyDetail&&h(React.Fragment,null,
            h('div',{className:'bw-tools'},
              h('label',{className:'bw-search'},glyph('search',16),
                h('input',{type:'search','aria-label':'查找环境或代理',value:proxyQuery,
                  placeholder:'搜索名称、编号、分组或代理',onChange:event=>setProxyQuery(event.target.value)}),
                proxyQuery&&iconButton('close','清空搜索',()=>setProxyQuery(''))),
              h('small',null,routes.length+' 个已配置代理 · 共 '+state.envs.length+' 个环境')),
            !!rows.length&&h('div',{className:'bw-route-row bw-route-head'},
              h('span',null,'环境名称'),h('span',null,'连接方式'),h('span',null,'检测结果'),h('span',null,'上次检测'),h('span',null,'操作')),
            ...rows.map(e=>h('div',{className:'bw-route-row',key:e.env_id},
              h('div',{className:'bw-identity'},h('strong',{'data-tip':e.display_name},e.display_name),h('small',null,tree.path(e.group))),
              h('span',{'data-tip':proxyLabel(e)},proxyLabel(e)),
              h('span',{'data-status':e.proxy_test?.stale?'':e.proxy_test?.status},canTestProxy(e)?status(e):'无需检测'),
              h('span',null,dateLabel(e.proxy_test?.at)),
              h('div',{className:'lm-actions'},iconButton('edit','设置代理 '+e.display_name,()=>begin(e,false,'network')),
                btn('检测',()=>startJob([e.env_id]),false,busyJob||!canTestProxy(e))))),
            !rows.length&&h('p',{className:'lm-empty'},needle?'没有匹配的环境或代理':'创建环境后，可在这里查看连接并检测代理。')));
      };
      const dataPage=()=>h('section',{className:'lm-enter'},
        !dataSection&&h(React.Fragment,null,h('p',{className:'lm-muted'},'选择要维护的数据；账号与网站登录数据均保存在本机。'),h('div',{className:'lm-destinations'},destination('环境配置备份','导出设置、查看备份与选择性恢复',()=>setDataSection('config')),destination('账号加密迁移','用迁移密码保护账号资料和 2FA 密钥',()=>setDataSection('portable')),destination('配置检查和操作记录','检查配置提醒、查看最近维护记录',()=>setDataSection('activity')))),
        dataSection==='config'&&h('section',{className:'lm-section lm-maintenance-content'},h('p',null,'保存环境设置，不包含账号密码、Cookie 和网站登录状态。恢复设置会保留本机现有网站数据。'),h('div',{className:'lm-actions'},btn('备份并导出配置',()=>run('backup',async()=>{download((await request('backup')).document,'蓝豆环境配置-'+Date.now()+'.json');await loadMaintenance();}),true),file('选择配置备份文件',async document=>{const r=await request('restore',{document});setRestore(r);setRestoreSource({document});setRestoreIds([]);})),
          !(maintenance?.backups||[]).length&&h('p',{className:'lm-empty'},'尚无配置备份。可以先创建一份备份。'),
          ...(maintenance?.backups||[]).slice(0,20).map(b=>h('div',{className:'lm-result',key:b.id},dateLabel(b.created_at)+' · '+b.count+' 个环境 · '+({'manual':'手动备份','before-remove':'移除前','before-restore':'恢复前'}[b.reason]||'配置备份'),btn('查看恢复内容',()=>run('preview',async()=>{setRestore(await request('restore',{backup_id:b.id}));setRestoreSource({backup_id:b.id});setRestoreIds([]);}))))),
        dataSection==='portable'&&h('section',{className:'lm-section lm-maintenance-content'},h('p',null,'加密包包含未绑定账号和共享绑定关系，不含网站登录数据。先恢复环境配置，再导入对应账号。'),h('label',{className:'lm-field'},h('span',null,'迁移密码（至少 10 位）'),h('input',{name:'transfer-password',type:'password',autoComplete:'new-password',value:transferPassword,onChange:e=>{setTransferPassword(e.target.value);setTransferPreview(null);}})),
          h('div',{className:'lm-actions'},btn('导出加密账号包',()=>run('portable',async()=>{download((await request('portable',{action:'export',password:transferPassword})).document,'蓝豆账号加密包-'+Date.now()+'.json');setTransferPassword('');})),file('选择加密账号包',async document=>{setTransfer(document);setTransferPreview(null);}),transfer&&btn('检查迁移包',()=>run('portable-preview',async()=>setTransferPreview(await request('portable',{action:'preview',password:transferPassword,document:transfer}))))),
          transferPreview&&h('div',{className:'lm-notice'},transferPreview.unbound_count>0&&h('p',null,'未绑定账号 · '+transferPreview.unbound_count+' 条，将加入账号库'),...transferPreview.environments.map(e=>h('p',{key:e.env_id},e.env_id+' · '+e.count+' 条账号 · '+(e.exists?'可以导入':'请先恢复此环境配置'))),btn('导入账号资料',()=>run('portable-import',async()=>{const r=await request('portable',{action:'import',password:transferPassword,document:transfer});setResults(r.results);setTransferPassword('');setTransferPreview(null);await refresh();}),true))),
        dataSection==='activity'&&h('section',{className:'lm-section lm-maintenance-content'},h('h3',null,'配置提醒'),!(maintenance?.issues||[]).length&&h('p',null,'未发现需要提醒的配置项'),...(maintenance?.issues||[]).map((i,n)=>h('p',{key:n},i.message+' · '+i.env_ids?.join('、'))),h('h3',null,'最近操作'),...(maintenance?.events||[]).slice(0,100).map(e=>h('p',{key:e.id},dateLabel(e.at)+' · '+({close:'关闭环境',create:'新建环境',edit:'修改配置',account_save:'保存账号',account_clear:'移除账号',backup:'配置备份',restore:'恢复配置',proxy_test:'代理检测',proxy_inspection:'批量检测'}[e.action]||'维护操作')+' · '+(e.env_id||'')))));
      const resumeDraft=()=>{if(!savedDraft)return;rememberScroll();setDraftPrompt(false);setEnvDetail('');setDataSection('');setProxyDetail(false);setForm(savedDraft.form);setInitial(savedDraft.initial);setEditing(savedDraft.editing);setDrafts(savedDraft.drafts||[]);setFocusEnv(savedDraft.focusEnv||focusEnv);setTab(savedDraft.tab||'envs');editorReturn.current=savedDraft.editorReturn||{tab:'envs',envDetail:'',dataSection:'',proxyDetail:false};setEditorSection(savedDraft.editorSection||'basic');setAccountEditing(!savedDraft.form&&!!savedDraft.drafts?.length);setSavedDraft(null);};
      const discardDraftAndBegin=()=>run('discard-draft',async()=>{clearTimeout(draftTimer.current);await enqueueDraft('clear');setSavedDraft(null);setDraftPrompt(false);await beginEditor();});
      const back=()=>run('back',async()=>{rememberScroll();setNotice('');setResults([]);if(form){await flushDraft();if(hasDraft)setSavedDraft(draftValue());setForm(null);setDrafts([]);const origin=editorReturn.current||{tab:'envs',envDetail:'',dataSection:'',proxyDetail:false};setTab(origin.tab);setEnvDetail(origin.envDetail);setDataSection(origin.dataSection);setProxyDetail(origin.proxyDetail);}else if(fingerprintEnv){setFingerprintEnv('');setFingerprintData(null);}else if(proxyDetail){setProxyDetail(false);if(envDetail)setTab('envs');}else if(inspecting){setInspecting(false);}else if(envDetail){setEnvDetail('');}else if(dataSection){setDataSection('');setTransferPassword('');setTransferPreview(null);}else if(tab==='imports'){setTab('envs');await refresh();}});
      const isSecondary=!!form||!!fingerprintEnv||!!envDetail||!!dataSection||proxyDetail||inspecting||tab==='imports';
      const pageTitle=form?(editing?'编辑环境':'新建环境'):fingerprintEnv?'指纹信息':proxyDetail?'代理检测结果':inspecting?'环境代理检测':envDetail?'环境详情':dataSection?({config:'环境配置备份',portable:'账号加密迁移',activity:'配置检查和操作记录'}[dataSection]):tab==='imports'?'批量新建 / 导入':'我的环境';
      const headerEnvironment=form?(editing?form:null):fingerprintEnv?fingerprintEnvironment:selectedEnvironment;
      const workspaceTabs=[['envs','环境'],['accounts','账号库'],['proxy','代理库'],['addons','拓展插件'],['data','备份与恢复']];
      const activateWorkspaceTab=event=>{
        if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
        const tabs=[...event.currentTarget.querySelectorAll('button')];
        const index=tabs.indexOf(event.target);
        if(index<0)return;
        event.preventDefault();
        const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+tabs.length+(event.key==='ArrowRight'?1:-1))%tabs.length;
        tabs[next].focus();tabs[next].click();
      };
      const modalAccountEditor=accountEditing&&drafts.length>0&&!form;
      const catalogOpen=tab==='envs'&&!isSecondary;
      const activeTab=form||envDetail||fingerprintEnv||tab==='imports'?'envs':tab;
      const showGroups=catalogOpen&&!sidebarHidden;
      React.useEffect(()=>{
        const narrow=doc.defaultView.matchMedia('(max-width:652px)');
        const adapt=()=>setSidebarHidden(narrow.matches);
        narrow.addEventListener('change',adapt);
        return()=>narrow.removeEventListener('change',adapt);
      },[doc]);
      // A delayed catalog can still be loading while runtime is already live.
      // Only interrupt the user on a confirmed failure.
      const connectionWarning=state.error||(state.live_status==='connecting'?state.proxy_warning:state.warning)||state.account_warning;
      React.useEffect(()=>{
        const key=e=>{
          if(e.defaultPrevented||e.isComposing||doc.querySelector('.bw-dialog,.bw-pop'))return;
          if((e.ctrlKey||e.metaKey)&&['k','f'].includes(e.key.toLowerCase())&&catalogOpen){
            e.preventDefault();panel.current?.querySelector('.bw-search input')?.select();return;
          }
          if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'&&form){
            e.preventDefault();
            if(!gate.current&&!conflict)content.current?.querySelector('button[type=submit]:not([disabled])')?.click();
            return;
          }
          if(e.key!=='Escape'||gate.current)return;
          e.preventDefault();
          if(isSecondary)back();
          else if(catalogOpen&&more)setMore(false);
          else if(catalogOpen&&query)updateView({query:''});
          else if(workspace)dismiss();
        };
        const blockDrop=e=>{if(e.dataTransfer?.types.includes('Files'))e.preventDefault();};
        doc.addEventListener('keydown',key);doc.addEventListener('dragover',blockDrop);doc.addEventListener('drop',blockDrop);
        return()=>{doc.removeEventListener('keydown',key);doc.removeEventListener('dragover',blockDrop);doc.removeEventListener('drop',blockDrop);};
      });
      React.useLayoutEffect(()=>{
        if(catalogOpen)content.current?.querySelector('.bw-table')?.scrollTo(0,0);
      },[actualPage,activeGroup,scope,query,sort,accountFilter,proxyFilter,size]);
      React.useEffect(()=>{
        if(!notice||busy||form||doc.querySelector('.bw-dialog'))return;
        const timer=setTimeout(()=>setNotice(''),5500);return()=>clearTimeout(timer);
      },[notice,busy,!!form]);
      return h('div',{ref:panel,className:'lan-manager lm-workspace bw-window','data-workspace-version':'8',
        'data-window':!!workspace,'data-addons':activeTab==='addons','data-catalog':catalogOpen,'data-groups':showGroups},
        h('style',null,CSS+WORKSPACE_CSS+WINDOW_CSS+LIBRARY_CSS+ADDON_CSS),
        h(WindowHeader,{workspace,tabs:workspaceTabs,tab:activeTab,onTab:goto,onKeyDown:activateWorkspaceTab,busy:!!busy,close:dismiss}),
        h('div',{className:'bw-body'},
          showGroups&&sidebar(),
          h('div',{className:'bw-main',onClickCapture:e=>{
            if(showGroups&&panel.current?.clientWidth<=652){e.stopPropagation();setSidebarHidden(true);}
          }},
            !catalogOpen&&activeTab!=='addons'&&h('header',{className:'lm-shell-header bw-page-header'},
              h('div',{className:'lm-head'},
                isSecondary&&iconButton('back','返回上一级',back),
                h('div',{className:'lm-heading'},h('h2',null,pageTitle==='环境详情'&&selectedEnvironment?selectedEnvironment.display_name:
                  isSecondary?pageTitle:workspaceTabs.find(([key])=>key===tab)?.[1]),
                  headerEnvironment&&h('div',{className:'lm-context'},h('small',null,tree.path(headerEnvironment.group)),h('small',null,headerEnvironment.env_id),
                    h(RuntimeIndicator,{status:runtime.states[headerEnvironment.env_id]}))),
                h('div',{className:'lm-actions lm-header-actions'},
                  !isSecondary&&iconButton('refresh','刷新',()=>run('refresh',async()=>{await refresh(true);if(resourceTab)await loadLibrary();if(tab==='data')await loadMaintenance();})),
                  !isSecondary&&tab==='proxy'&&btn('节点库',()=>setNodeDialog(true)),
                  !isSecondary&&tab==='proxy'&&btn('代理检测',()=>{rememberScroll();setInspecting(true);setNotice('');}),
                  !isSecondary&&(resourceTab?h('button',{type:'button',className:'lm-primary',disabled:!!busy,onClick:()=>editResource(resourceKind)},glyph('plus',16),'添加'+resourceLabel(resourceKind)):
                    btn('新建环境',beginNewEnvironment,true)),
                  pageTitle==='环境详情'&&selectedEnvironment&&h(React.Fragment,null,
                    selectedEnvironmentMenu(selectedEnvironment),btn('编辑环境',()=>begin(selectedEnvironment)),
                    closeButton(selectedEnvironment),
                    btn(selectedEnvironment.env_id===actualActive?'回到网页':'打开环境',()=>openEnvironment(selectedEnvironment),true))))),
            catalogOpen&&savedDraft&&h('div',{className:'bw-saved-draft'},h('span',null,'有一份未完成的'+(savedDraft.form?'环境':'账号')+'草稿'),
              btn('继续编辑',resumeDraft),btn('放弃草稿',()=>run('discard',async()=>{
                if(!await confirmInApp('清除未保存的草稿内容？','放弃草稿','放弃'))return;
                await enqueueDraft('clear');setSavedDraft(null);
              }))),
            h('main',{ref:content,id:'lm-workspace-content',className:'lm-content',tabIndex:-1,onScroll:rememberScroll,
              'aria-label':'我的环境内容','aria-busy':state.loading||!!busy},
          h('div',{className:'lm-toast-layer',hidden:tab==='imports'&&!form,'aria-live':'polite'},
            (connectionWarning)&&h('div',{className:'lm-notice lm-connection lm-toast',role:'status'},connectionWarning,btn('重新连接',()=>run('connect',refresh))),
            notice&&h('div',{className:'lm-notice lm-toast',role:'status'},notice,iconButton('close','关闭提示',()=>setNotice(''))),busy&&!confirmation&&h('div',{className:'lm-busy lm-toast',role:'status'},({save:'正在保存环境…',open:'正在打开网页…',restore:'正在恢复配置…',bulk:'正在更新所选环境…',restart:'正在重启环境…'})[busy]||'正在处理…'),
          ),
          h(BatchImportPage,{hidden:tab!=='imports'||!!form,envs:state.envs,platforms,groupOptions,workspaceNotice:notice,connectionWarning,onChanged:()=>{refresh();runtimeStatus.invalidate();window.dispatchEvent(new Event('lan-env-imported'));}}),!catalogOpen&&activeTab!=='addons'&&resultView,form?editor():tab==='addons'?h(AddonPage,{doc}):tab==='imports'?null:tab==='envs'?(fingerprintEnv?fingerprintPage():envDetail?environmentPage():envList()):tab==='proxy'&&(inspecting||proxyDetail)?proxyPage():resourceTab?resourcePage(resourceKind):dataPage()))),
        h(WorkspaceTooltip,{panel}),
        confirmation&&h(WorkspaceDialog,{title:confirmation.title,onClose:()=>confirmation.answer(false),
          footer:h('div',{className:'lm-actions'},
            h('button',{type:'button','data-autofocus':true,onClick:()=>confirmation.answer(false)},'取消'),
            h('button',{type:'button',className:'lm-primary',onClick:()=>confirmation.answer(true)},confirmation.accept))},
          h('p',{className:'bw-confirm-text'},confirmation.message),confirmation.extra),
        modalAccountEditor&&h(WorkspaceDialog,{title:'编辑平台账号',context:'所属环境：'+(current?.display_name||focusEnv)+' · '+focusEnv,onClose:closeAccountEditor,locked:!!busy,footer:h('div',{className:'lm-actions'},btn('稍后继续',closeAccountEditor),btn('保存全部账号',()=>run('accounts-save',async()=>{if(await saveAccounts(focusEnv)){clearTimeout(draftTimer.current);await enqueueDraft('clear');setSavedDraft(null);setAccountEditing(false);}await refresh();}),true))},notice&&h('p',{role:'status',className:'lm-notice'},notice),resultView,accountEditor),
        accountDetails(),
        picker&&form&&pickerDialog(),
        resourceEdit&&resourceEditor(),
        currentBinding&&h(BindingDialog,{kind:binding.kind,row:currentBinding,environments:state.envs,busy:!!busy,notice,
          onClose:()=>{setBinding(null);setNotice('');},
          onVisit:id=>{const env=state.envs.find(e=>e.env_id===id);if(env){setBinding(null);setFocusEnv(id);manageEnvironment(env);}},
          onBind:env=>bindToEnvironment(binding.kind,currentBinding,env),onUnbind:b=>unbindResource(binding.kind,currentBinding,b)}),
        nodeDialog&&h(WorkspaceDialog,{title:'节点库',locked:!!busy,onClose:()=>{setNodeDialog(false);setNodeEntry(null);setNodeConfirmation(null);}},nodeLibraryEditor()),
        draftPrompt&&h(WorkspaceDialog,{title:'发现未完成草稿',context:'之前填写的环境或账号设置尚未保存。请选择如何处理。',onClose:()=>setDraftPrompt(false),locked:!!busy,footer:h('div',{className:'lm-actions'},btn('取消',()=>setDraftPrompt(false)),btn('继续编辑草稿',resumeDraft,true),btn('放弃草稿并新建',discardDraftAndBegin))},h('p',null,'继续编辑会恢复上次填写内容；放弃草稿会清除未保存内容并打开空白的新建环境页面。')),
        groupDialog&&h(WorkspaceDialog,{title:groupDialog.id?'移动到分组':groupDialog.key?'编辑分组':groupDialog.parent?'新建二级分组':'新建分组',
          onClose:()=>setGroupDialog(null),locked:!!busy,
          footer:h('div',{className:'lm-actions'},btn('取消',()=>setGroupDialog(null)),
            btn(groupDialog.id?'移动':groupDialog.key?'保存':'创建分组',saveGroup,true,!groupDialog.id&&!groupDialog.name.trim()))},
          groupDialog.id?select('目标分组',groupDialog.name,name=>setGroupDialog({...groupDialog,name,error:''}),groupOptions):
            h(React.Fragment,null,
              !tree.children.get(groupDialog.key)?.length&&select('上级分组',groupDialog.parent||'',
                parent=>setGroupDialog({...groupDialog,parent,error:''}),
                [['','无上级（一级分组）'],...tree.roots.filter(key=>key!==groupDialog.key).map(key=>[key,tree.label(key)])]),
              h('label',{className:'lm-field'},h('span',null,'分组名称'),
                h('input',{value:groupDialog.name,maxLength:80,disabled:!!busy,'data-autofocus':true,
                  onKeyDown:e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing){e.preventDefault();saveGroup();}},
                  onChange:event=>setGroupDialog({...groupDialog,name:event.target.value,error:''})}))),
          groupDialog.error&&h('p',{role:'alert',className:'lm-error'},groupDialog.error)),
        bulkDialog&&h(WorkspaceDialog,{title:'批量操作',onClose:()=>setBulkDialog(false),locked:!!busy},h('p',null,'已选 '+selected.length+' 个环境，跨页选择保留'),h('details',null,h('summary',null,'查看操作范围'),h('p',{className:'lm-muted'},selected.join('、'))),resultView,
          h('section',{className:'lm-section'},h('h3',null,'批量分组'),select('目标分组',bulkGroup,setBulkGroup,groupOptions),btn('设置分组',()=>run('bulk',async()=>{const r=await request('bulk',{env_ids:selected,fields:{group:bulkGroup}});setResults(r.results);await refresh();}))),
          h('section',{className:'lm-section'},h('h3',null,'批量标签'),h('label',{className:'lm-field'},h('span',null,'标签（逗号分隔）'),h('input',{placeholder:'新标签，逗号分隔',value:bulkTags,onChange:e=>setBulkTags(e.target.value)})),btn('设置标签',()=>run('bulk',async()=>{const r=await request('bulk',{env_ids:selected,fields:{tags:bulkTags}});setResults(r.results);await refresh();}))),
          h('section',{className:'lm-section'},h('h3',null,'网络检测'),btn('检测所选代理',()=>{setBulkDialog(false);startJob(selected);}))),
        versions&&h(WorkspaceDialog,{title:'历史版本',onClose:()=>setVersions(null),locked:!!busy},h('h3',null,versions.env.display_name),notice&&h('p',{role:'status'},notice),!versions.items.length&&h('p',null,'暂无历史修改记录'),...versions.items.map(v=>h('div',{className:'lm-result',key:v.id},dateLabel(v.at),h('details',null,h('summary',null,'查看此版本设置'),h('dl',null,...Object.entries(v.config).flatMap(([k,val])=>[h('dt',{key:k},LABELS[k]||k),h('dd',{key:k+'v'},val||'空')]))),btn('恢复此版本',()=>run('history-restore',async()=>{if(!await confirmInApp('恢复此版本配置？账号与网站数据保留。'))return;await request('history',{action:'restore',env_id:versions.env.env_id,version_id:v.id,revision:versions.env.revision});setVersions(null);await refresh();setNotice('已恢复配置版本，网络或身份设置需重启生效');}))))),
        restore&&h(WorkspaceDialog,{title:'确认恢复内容',onClose:()=>setRestore(null),locked:!!busy,footer:btn('恢复所选环境',()=>run('restore',async()=>{const r=await request('restore',{...restoreSource,action:'apply',preview_token:restore.preview_token,env_ids:restoreIds});setResults(r.results);await refresh();await loadMaintenance();if(r.ok)setRestore(null);else{const next=await request('restore',restoreSource);setRestore(next);setRestoreIds(next.changes.filter(c=>restoreIds.includes(c.env_id)).map(c=>c.env_id));}setNotice(r.ok?'配置恢复完成；账号和网站数据保留，配置变更需重启生效':'部分恢复未完成，剩余项目已重新预览。');}),true,!restoreIds.length)},h('p',null,'仅更新勾选环境，账号和网站数据保留。'),notice&&h('p',{role:'status',className:'lm-notice'},notice),resultView,!restore.changes.length&&h('p',null,'备份与当前配置一致，无需恢复。'),...restore.changes.map(c=>h('div',{className:'lm-result',key:c.env_id},h('label',{className:'lm-check'},h('input',{type:'checkbox',checked:restoreIds.includes(c.env_id),onChange:e=>setRestoreIds(old=>e.target.checked?[...old,c.env_id]:old.filter(x=>x!==c.env_id))}),c.display_name+' · '+(c.action==='create'?'找回 / 新增':'更新配置')),h('dl',null,...c.fields.flatMap(k=>[h('dt',{key:k},LABELS[k]||k),h('dd',{key:k+'v'},(c.before?.[k]||'空')+' → '+(c.after?.[k]||'空'))]))))));
    }
    const ADDON_CSS=`
      .bw-window[data-addons=true] .lm-content{display:flex;flex-direction:column;padding:0;overflow:hidden}
      .ba-view{display:flex;flex:1;flex-direction:column;min-height:0;min-width:0;line-height:1.5}
      .ba-header,.ba-tools,.ba-filter,.ba-info,.ba-top,.ba-meta,.ba-preview,.ba-shortcuts,.ba-property,.ba-flash{
        display:flex;gap:10px;align-items:center;min-width:0
      }
      .ba-header{padding:21px var(--bw-gap) 16px;flex-wrap:wrap}
      .ba-header h2{font-size:20px;letter-spacing:.1px}
      .ba-sync,.ba-status{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;font-size:12px;color:var(--bw-dim)}
      .ba-sync{margin-left:4px}
      .ba-sync::before,.ba-status::before{content:'';width:6px;height:6px;border-radius:50%;background:currentColor;flex:none}
      .ba-sync[data-live=true]::before{background:light-dark(#1da076,#55c3a1)}
      .ba-tools{margin-left:auto;flex-wrap:wrap;gap:9px}
      .bw-window .ba-tools button,.ba-preview{display:flex;align-items:center;justify-content:center;gap:6px;white-space:nowrap}
      .bw-window .ba-tools button{height:35px}
      .bw-window .ba-tools .ba-switch{border:0;gap:10px;padding-inline:7px 12px}
      .ba-track{display:flex;align-items:center;width:32px;height:18px;border-radius:10px;padding:2px;background:light-dark(#c6cbd5,#686d79)}
      .ba-track::before{content:'';display:block;width:14px;height:14px;border-radius:50%;background:white;box-shadow:0 1px 3px #0002;transition:transform .14s}
      [aria-checked=true]>.ba-track{background:var(--bw-brand)}
      [aria-checked=true]>.ba-track::before{transform:translateX(14px)}
      .ba-filter{padding:0 var(--bw-gap) 16px;flex-wrap:wrap}
      .ba-filter .bl-filters{margin-right:auto}
      .ba-filter .bl-filters button,.ba-mode button{white-space:nowrap}
      .ba-filter .bl-filters button>span{opacity:.82}
      .bw-window .ba-filter .bl-search{max-width:300px;min-width:165px}
      .bw-window .ba-filter .bw-select{width:auto;gap:8px;font-size:13px;min-height:37px}
      .ba-flash{justify-content:space-between;padding:5px 10px 5px 14px;margin:0 var(--bw-gap) 12px;background:var(--bw-selected);color:var(--bw-hit);border-radius:9px}
      .ba-flash[data-warning=true],.ba-message[data-tone=warn]{color:light-dark(#955012,#ffce8b);background:light-dark(#fff6e8,#e794201b)}
      .ba-scroll{flex:1;overflow:auto;overscroll-behavior:contain;padding:1px var(--bw-gap) 24px}
      .ba-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,292px),1fr));gap:15px;align-content:start}
      .ba-card{border:1px solid var(--lm-border);padding:18px 18px 14px;border-radius:14px;min-width:0;
        background:var(--lm-bg);display:flex;flex-direction:column;transition:box-shadow .14s,border-color .14s}
      .ba-card:is(:hover,:focus-within){border-color:color-mix(in srgb,var(--bw-brand) 28%,var(--lm-border));box-shadow:0 4px 15px #222e5109}
      .ba-top{gap:11px}
      .ba-avatar{display:grid;place-items:center;width:42px;height:42px;border-radius:12px;flex:none;overflow:hidden;
        font:650 20px/1 system-ui;color:var(--bw-hit);background:var(--bw-selected)}
      .ba-avatar[data-kind=mcp]{background:light-dark(#e4f6f2,#1f3b38);color:light-dark(#137966,#7bdbc8)}
      .ba-avatar[data-kind=browser]{background:light-dark(#f1edff,#382e54);color:light-dark(#7452cb,#c2afff)}
      .ba-avatar[data-symbol=sheet]{background:light-dark(#fff1db,#473728);color:light-dark(#ab6018,#f9c77e)}
      .ba-avatar[data-symbol=boxes]{background:light-dark(#f3edff,#382953);color:light-dark(#7650c6,#c9b4ff)}
      .ba-avatar[data-symbol=layout]{background:light-dark(#ffedf2,#47293b);color:light-dark(#b3406d,#fba6ca)}
      .ba-avatar[data-symbol=diagnostic]{background:light-dark(#e9f4fa,#253947);color:light-dark(#2a789e,#93d0ea)}
      .ba-avatar:has(img){background:var(--bw-soft);padding:5px}
      .ba-avatar img{width:100%;height:100%;object-fit:contain}
      .ba-title{min-width:0;flex:1}
      .bw-window button.ba-name,.bw-window button.ba-text{border:0;min-height:0;max-width:100%;padding:0}
      .bw-window button.ba-name,.ba-meta>span,.ba-info .ba-text>span,.ba-source{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .bw-window button.ba-name{font-size:15px;line-height:1.5;font-weight:630;text-align:left;border-radius:3px}
      .bw-window .ba-card :is(.ba-name,.ba-text):hover:not(:disabled){color:var(--bw-hit);background:transparent}
      .ba-meta{font-size:12px;line-height:1.55;color:var(--bw-dim);gap:8px;margin-top:2px}
      .ba-meta>span:first-child{flex:none}
      .ba-meta>span+span::before{content:'·';padding-right:8px}
      .ba-status{align-self:flex-start;font-size:12px;margin-top:2px;gap:5px}
      .ba-meta .ba-status{flex:none;margin:0 0 0 auto;overflow:visible;display:inline-flex;gap:5px;align-self:center}
      .ba-meta .ba-status::before{content:'';padding:0}
      .ba-meta>span:nth-child(2){min-width:0}
      .ba-status[data-tone=ok]{color:light-dark(#15815a,#6bcda6)}
      .ba-status[data-tone=issue]{color:light-dark(#ac550c,#ffbd77)}
      .ba-status[data-tone=wait]{color:var(--bw-hit)}
      .bw-window p.ba-description{font-size:13px;color:color-mix(in srgb,var(--bw-text) 74%,var(--bw-dim));line-height:1.65;
        height:3.3em;margin:14px 0 11px;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
      .ba-info{font-size:12px;color:var(--bw-dim);gap:13px;height:23px}
      .bw-window button.ba-text{display:flex;align-items:center;gap:4px;color:inherit;font-size:12px;min-width:0;white-space:nowrap}
      .bw-window button.ba-linked{color:var(--bw-hit);flex:none}
      .bw-window button.ba-detail{margin-left:auto;flex:none;gap:2px}
      .ba-buttons{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;padding-top:13px;border-top:1px solid var(--bw-line);margin-top:11px}
      .bw-window .ba-buttons button{padding:5px 7px;min-height:31px;white-space:nowrap}
      .bw-window .ba-buttons button:disabled{background:var(--bw-soft);color:var(--bw-dim);border-color:transparent;opacity:.58}
      .bw-window .ba-buttons button.ba-enable:not(:disabled){color:var(--bw-hit);background:var(--bw-selected);border-color:transparent}
      .bw-window .ba-buttons button.ba-enable:hover:not(:disabled){background:color-mix(in srgb,var(--bw-brand) 18%,var(--lm-bg))}
      .bw-window button.ba-uninstall:not(:disabled){color:var(--lm-danger)}
      .bw-window button.ba-uninstall:hover:not(:disabled){background:color-mix(in srgb,var(--lm-danger) 8%,var(--lm-bg))}
      .bw-window button.ba-destructive{background:light-dark(#cc3935,#c43836);border-color:transparent;color:white}
      .bw-window button.ba-destructive:hover:not(:disabled){background:#b62928}
      .ba-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;padding:52px 18px;gap:15px;color:var(--bw-dim)}
      .ba-empty strong{font-size:16px;color:var(--bw-text)}
      .bw-window .bw-dialog:has(.ba-form){width:min(490px,calc(100vw - 38px))}
      .ba-form,.ba-field,.ba-properties{display:grid;gap:12px;min-width:0;grid-template-columns:minmax(0,1fr)}
      .ba-field{gap:6px}
      .bw-window .ba-form :is(input[type=search],.ba-field input){width:100%;min-height:37px;border:1px solid var(--lm-border);border-radius:8px;
        padding:7px 11px;color:var(--bw-text);background:var(--lm-bg)}
      .bw-window .ba-form input[type=search]::-webkit-search-cancel-button{display:none}
      .bw-window .ba-mode button{flex:1;justify-content:center}
      .ba-property{align-items:flex-start;gap:14px}
      .ba-property>span:first-child{flex:0 0 70px;color:var(--bw-dim)}
      .ba-property code,.ba-path{font-size:12px;white-space:pre-wrap;user-select:text}
      .ba-preview,.ba-message,.ba-choices,.ba-properties,.ba-permissions{border-radius:9px;background:var(--bw-soft);padding:11px 13px}
      .ba-properties{gap:6px}
      .ba-preview{justify-content:flex-start;white-space:normal;gap:10px}
      .ba-preview>strong{font-size:15px;min-width:0;overflow-wrap:anywhere}
      .ba-preview>.ba-status,.ba-preview>small{margin-left:auto}
      .bw-window .ba-form p{font-size:13px;margin:0;white-space:pre-line;overflow-wrap:anywhere}
      .ba-shortcuts{flex-wrap:wrap}
      .ba-choices{max-height:min(34vh,330px);overflow:auto;overscroll-behavior:contain;background:none;border:1px solid var(--bw-line);padding-block:2px}
      .bw-window label.ba-choice{display:flex;align-items:flex-start;gap:10px;cursor:pointer;margin:0;padding:10px 0}
      .ba-removed{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 0}
      .ba-removed span{min-width:0;display:grid;gap:3px}
      .ba-removed button{white-space:nowrap;flex:none}
      .ba-flash[data-warning=false]{position:absolute;bottom:16px;left:50%;transform:translateX(-50%);z-index:5;margin:0;
        background:light-dark(#303744,#e8edf5);color:light-dark(#fff,#222831);box-shadow:0 2px 15px #0001;max-width:90%;pointer-events:none}
      .ba-flash[data-warning=false] button{pointer-events:auto;color:inherit}
      .ba-removed+.ba-removed,.ba-choice+.ba-choice{border-top:1px solid var(--bw-line)}
      .bw-window .ba-choice input[type=checkbox]{margin-top:3px;flex:none}
      .ba-choice[data-disabled=true]{opacity:.72;cursor:default}
      .ba-choice strong,.ba-choice small{display:block;font-weight:500;overflow-wrap:anywhere}
      .bw-window .ba-choice small{font-size:12px;font-weight:400;margin-top:2px}
      @container lm-panel (max-width:960px){
        .bw-window .bw-titlebar .lm-tabs button{padding-inline:10px}
        .ba-sync{display:none}
        .ba-grid{gap:12px}
        .bw-window .ba-filter .bl-filters button{padding-inline:9px}
      }
      @container lm-panel (max-width:780px){
        .ba-filter{gap:9px}
        .ba-filter .bl-filters{width:100%;justify-content:space-between;overflow:auto}
        .ba-filter .bl-filters button{flex:1;justify-content:center}
        .bw-window .ba-filter .bl-search{max-width:none}
        .ba-header{padding-block:13px}
        .ba-card{padding:14px}
        .ba-tools{gap:5px}
        .ba-grid{grid-template-columns:repeat(auto-fill,minmax(min(100%,265px),1fr))}
      }
      @container lm-panel (max-width:580px){
        .ba-header h2{display:none}
        .ba-tools{width:100%;margin:0;justify-content:space-between}
        .bw-window .ba-tools button{font-size:12px;padding-inline:7px}
        .bw-window .ba-tools .ba-switch{padding:0;gap:6px}
        .ba-header button.ba-native svg{display:none}
        .bw-window .ba-filter .bl-filters button{font-size:12px;gap:4px;padding:4px}
        .ba-filter .bl-search{min-width:110px}
        .ba-filter .bl-filters span{display:none}
        .ba-scroll{padding-bottom:12px}
      }
      @container lm-panel (max-width:420px){
        .bw-window .ba-filter .bl-search{min-width:100px}
        .bw-window .ba-filter .bw-select{font-size:12px;gap:5px;padding-inline:6px}
        .bw-window .ba-filter .bw-select>svg:first-child{display:none}
        .ba-header .ba-tools .ba-native{display:none}
      }
    `;
    const LIBRARY_CSS=`
      .bw-window .bl-page-content,.bw-window .bl-table{min-width:0}
      .bw-window .lm-header-actions .lm-primary{display:inline-flex;justify-content:center;align-items:center;gap:6px;height:36px;white-space:nowrap}
      .bw-window .bl-tools,.bw-window .bl-actions,.bw-window .bl-page,.bw-window .bl-option{
        display:flex;align-items:center;gap:8px;min-width:0
      }
      .bw-window .bl-tools{gap:14px;justify-content:space-between;flex-wrap:wrap;margin:0 0 18px}
      .bw-window .bl-search{position:relative;display:flex;align-items:center;min-width:180px;max-width:410px;flex:1;color:var(--bw-dim)}
      .bw-window .bl-search>svg{position:absolute;left:12px;pointer-events:none}
      .bw-window .bl-search input{width:100%;height:37px;padding:7px 34px 7px 36px;border:1px solid var(--lm-border);background:var(--lm-bg);color:var(--bw-text);border-radius:9px}
      .bw-window .bl-search input::-webkit-search-cancel-button{display:none}
      .bw-window .bl-search button.bw-icon{position:absolute;right:5px;width:27px;height:27px;min-height:0;padding:4px}
      .bw-window form[data-editor-section=network] .lm-grid+.lm-actions{margin-top:16px}
      .bw-window .lm-network-fields>.lm-grid>:first-child{grid-column:1/-1}
      .bw-window .lm-network-fields>.lm-grid>:first-child>.bw-select{width:100%}
      .bw-window .bl-filters{display:flex;align-items:center;gap:3px;background:var(--bw-soft);border-radius:9px;padding:3px}
      .bw-window .bl-filters button{display:flex;align-items:center;min-height:30px;border:0;padding:5px 12px;gap:7px;font-size:13px;color:var(--bw-dim);border-radius:7px}
      .bw-window .bl-filters button[aria-pressed=true]{box-shadow:0 1px 3px #15193512;background:var(--lm-bg);color:var(--bw-hit);font-weight:600}
      .bw-window .bl-filters span,.bw-window .bl-page{font-variant-numeric:tabular-nums;font-size:12px}
      .bw-window .bl-list{min-width:0}
      .bw-window .bl-row{
        display:grid;align-items:center;grid-template-columns:minmax(168px,1.3fr) minmax(130px,.9fr) minmax(155px,1fr) 238px;
        column-gap:16px;padding:14px 15px;min-height:75px;border-bottom:1px solid var(--bw-line)
      }
      .bw-window .bl-table[data-library=account] .bl-row{grid-template-columns:minmax(168px,1.3fr) minmax(130px,.9fr) minmax(155px,1fr) 184px}
      .bw-window .bl-table[data-picker=true] .bl-row{grid-template-columns:minmax(160px,1.3fr) minmax(115px,.85fr) minmax(136px,1fr) 78px}
      .bw-window .bl-columns{min-height:40px;padding-block:8px;color:var(--bw-dim);background:var(--bw-soft);border-radius:9px 9px 0 0;border:0;font-size:12px}
      .bw-window .bl-columns>:last-child{padding-left:10px}
      .bw-window article.bl-row:hover{background:var(--bw-soft)}
      .bw-window .bl-row>*,.bw-window .bl-name>div,.bw-window .bl-name,.bw-window .bl-option>div,.bl-assignment{min-width:0}
      .bw-window .bl-name{display:flex;align-items:center;gap:12px}
      .bw-window .bl-icon{display:grid;place-items:center;width:36px;height:36px;flex:none;border-radius:11px;background:var(--bw-selected);color:var(--bw-hit)}
      .bw-window .bl-row small,.bw-window .bl-row strong,.bw-window .bl-name small,.bw-window .bl-name strong,
      .bw-window .bl-option small,.bw-window .bl-details>span,.bw-window .bl-option strong{
        display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;line-height:1.6
      }
      .bw-window .bl-name strong,.bw-window .bl-option strong{font-weight:600;font-size:14px}
      .bw-window .bl-row small,.bw-window .bl-name small,.bw-window .bl-option small,.bl-binding-list small{
        font-size:12px;color:var(--bw-dim);margin-top:3px
      }
      .bw-window .bl-details small[data-ok=true]{color:light-dark(#077953,#7ad3a9)}
      .bw-window .bl-details small[data-ok=false]{color:var(--lm-danger)}
      .bw-window .bl-bindings{display:block;text-align:left;padding:3px 5px;border:0;border-radius:7px;width:100%;margin-left:-5px}
      .bw-window .bl-bindings:hover:not(:disabled){background:var(--bw-selected)}
      .bw-window .bl-assignment>span{display:flex;align-items:center;gap:7px;font-size:13px;color:var(--bw-dim)}
      .bl-assignment i{display:inline-block;width:7px;height:7px;border-radius:50%;background:light-dark(#b1b9c8,#778092)}
      .bw-window .bl-assignment[data-bound=true]>span{color:var(--bw-hit)}
      .bl-assignment[data-bound=true] i{background:var(--bw-brand)}
      .bw-window .bl-actions{justify-content:flex-start;gap:7px}
      .bw-window .bl-actions button,.bw-window .bl-option button{font-size:13px;min-height:32px;height:auto;padding:5px 10px;white-space:nowrap}
      .bw-window .bl-actions button.bw-more{padding:4px 5px;width:30px}
      .bw-window .bl-actions button:first-child,.bw-window button.bl-select{border-color:color-mix(in srgb,var(--bw-brand) 28%,var(--lm-bg));color:var(--bw-hit)}
      .bw-window .bl-actions button:disabled{cursor:default}
      .bw-window .bl-page{justify-content:flex-end;padding-top:14px;color:var(--bw-dim)}
      .bw-window .bl-empty{min-height:250px;margin:10px auto 0;padding:25px;text-align:center}
      .bw-window .bl-empty p{max-width:32em}
      .bw-window .bl-empty>span{display:grid;place-items:center;border-radius:15px;width:54px;height:54px;background:var(--bw-selected);color:var(--bw-hit);margin:auto}
      .bw-window .bl-empty h3{margin:14px 0 7px;font-size:16px}
      .bw-window .bl-empty .lm-primary{margin-top:12px}
      .bw-window .bw-dialog:has(.bl-table){width:min(920px,calc(100vw - 44px));max-width:none}
      .bw-window .bw-dialog:has(.bl-edit){width:min(770px,calc(100vw - 44px));max-width:none}
      .bw-window .bw-dialog:has(.bl-bind-dialog){width:min(600px,calc(100vw - 44px))}
      .bw-window .bl-edit>.lm-account-edit{margin:0;border:0;padding:0;background:none}
      .bw-window .bl-edit>.lm-account-edit>.lm-head{display:none}
      .bw-window .bl-edit .lm-grid{gap:16px 18px}
      .bw-window .bl-edit>.lm-field{margin-bottom:18px}
      .bw-window .bl-edit .lm-check{margin-top:12px}
      .bw-window .bl-edit .lm-notice{margin-bottom:0}
      .bw-window .bl-review>div{margin:14px 0 6px}
      .bw-window .bl-review>div>strong{display:block;font-weight:600;overflow-wrap:anywhere}
      .bw-window .bl-binding-list{margin:9px 0 16px;padding:8px 13px;border-radius:8px;background:var(--bw-soft);max-height:160px;overflow:auto}
      .bw-window .bl-binding-list>div{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;padding:3px 0;gap:4px 10px}
      .bw-window .bl-binding-list small{margin:0}
      .bw-window .bl-bind-dialog h4{font-size:14px;font-weight:600;margin:20px 0 8px}
      .bw-window .bl-bind-dialog>.bl-name{padding:12px;background:var(--bw-soft);border-radius:10px}
      .bw-window .bl-bind-dialog .bl-search{max-width:100%}
      .bw-window .bl-option{padding:11px 0;border-bottom:1px solid var(--bw-line);gap:12px}
      .bw-window .bl-option>:first-child{flex:1}
      .bw-window .bl-option>button{flex:none}
      .bw-window .bl-pending .lm-account-edit{margin-top:16px}
      .bw-window .bl-pending .lm-head{flex-wrap:wrap}
      .bw-window .bl-option>.bl-name{max-width:unset}
      .bw-window .bl-edit .lm-network-fields{display:grid;gap:12px}
      @media(max-width:940px){
        .bw-window .bl-table .bl-row,.bw-window .bl-table[data-picker=true] .bl-row,.bw-window .bl-table[data-library=account] .bl-row{
          grid-template-columns:minmax(160px,1.2fr) minmax(120px,1fr) 235px;padding-inline:10px;gap:12px}
        .bw-window .bl-table[data-picker=true] .bl-row{grid-template-columns:minmax(146px,1fr) minmax(132px,1fr) 78px}
        .bw-window .bl-row .bl-details{display:none}
      }
      @media(max-width:650px){
        .bw-window .bl-table .bl-row,.bw-window .bl-table[data-picker=true] .bl-row,.bw-window .bl-table[data-library=account] .bl-row{
          grid-template-columns:minmax(0,1fr) minmax(114px,.7fr);padding-inline:4px;gap:10px}
        .bw-window .bl-table .bl-columns{display:none}
        .bw-window .bl-actions{grid-column:1/-1;justify-content:flex-end}
        .bw-window .bl-tools{align-items:stretch;flex-direction:column}
        .bw-window .bl-tools .bl-search{max-width:none}
        .bw-window .bl-filters{width:max-content;max-width:100%}
        .bw-window .bl-filters button{padding-inline:8px}
        .bw-window .bl-option{gap:6px;flex-wrap:wrap}
        .bw-window .bl-name{gap:8px}
      }
    `;
    const WORKSPACE_CSS=`
      .lm-import-form{border:0;padding:0;margin:0;min-width:0}
      .lm-import-page[hidden]{display:none!important}
      .lm-import-page{animation:lm-enter .15s ease-out}
      .lm-import-page .lm-subnav{flex-wrap:wrap}
      .lm-import-page .lm-check{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;flex:none}
      .lm-import-page input[type=radio]{width:16px;height:16px;flex:none;padding:0;margin:0;accent-color:#2874db}
      .lm-import-history-toggle{margin-left:auto}
      .lm-import-result-tools{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:10px 0}
      .lm-import-result-tools input{flex:1;min-width:130px;width:auto}
      .lm-import-result-tools select{width:auto;max-width:150px}
      .lm-import-result-tools small{white-space:nowrap}
      .lm-import-history-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px;padding:10px 0;border-bottom:1px solid var(--dsw-alias-border-l2,#e4e8ee);align-items:center;font-size:12px}
      .lm-import-history-row small{display:block;margin-top:4px;color:var(--dsw-alias-text-secondary,#687386);overflow-wrap:anywhere}
      @media(max-width:760px){.lm-import-history-row{grid-template-columns:minmax(0,1fr)}.lm-import-history-row .lm-actions{justify-content:flex-end}}
      .lm-import-feedback{min-height:30px;padding:8px 0;color:var(--dsw-alias-text-secondary,#687386);font-size:12px}
      .lm-import-page textarea{width:100%;box-sizing:border-box;resize:vertical;min-height:80px}
      .lm-import-page progress{width:100%;height:7px;accent-color:#2874db;transition:opacity .15s}
      .lm-import-rows{border:1px solid var(--dsw-alias-border-l2,#dce2e9);border-radius:8px;overflow:hidden}
      .lm-import-row{display:grid;grid-template-columns:30px minmax(0,1fr) 56px;gap:8px;align-items:start;padding:8px 10px;border-bottom:1px solid var(--dsw-alias-border-l2,#e7ebf0);font-size:12px}
      .lm-import-row:last-child{border-bottom:0}.lm-import-row strong,.lm-import-row small{display:block;overflow-wrap:anywhere}
      .lm-import-row small{margin-top:3px;color:var(--dsw-alias-text-secondary,#687386)}.lm-import-row p{margin:4px 0 0}
      .lm-import-row[data-status=success]>span:last-child{color:#16834b}.lm-import-row[data-status=invalid]>span:last-child,.lm-import-row[data-status=failed]>span:last-child{color:#bc3e42}
      .lm-import-reference{max-height:160px;overflow:auto;font-size:12px;line-height:1.8}
      @media(prefers-reduced-motion:reduce){.lm-import-page{animation:none}}

      .lan-manager.lm-workspace{max-width:none;font-size:14px;padding:0;flex:1;min-width:0;min-height:0;height:100%;display:flex;flex-direction:column;overflow:hidden;--lm-duration:160ms;--lm-motion:cubic-bezier(.2,.8,.2,1)}
      .lm-shell-header{flex:none;padding:12px 20px 8px;border-bottom:1px solid var(--lm-border);background:var(--lm-bg)}
      .lm-shell-header .lm-head{margin:0}.lm-shell-header h2{overflow-wrap:anywhere}
      .lan-manager .lm-tabs{flex:none;margin:0;padding:6px 20px;overflow-x:auto;white-space:nowrap}.lm-tabs button{flex-shrink:0}
      .lm-content{position:relative;flex:1;min-height:0;min-width:0;overflow-y:auto;overscroll-behavior-y:contain;scrollbar-gutter:stable;padding:6px 20px 16px;scroll-padding-block:16px;outline-offset:-2px}
      .lm-connection{display:flex;align-items:center;justify-content:space-between;gap:10px}.lan-manager .lm-connection{padding:8px 12px}.lm-connection button{padding:2px 6px;flex-shrink:0}.lm-content form>.lm-section{border-top:0}.lm-content:focus-visible{outline:2px solid var(--lm-blue)}
      .lm-content::-webkit-scrollbar,.lm-modal-body::-webkit-scrollbar{display:block;width:10px}.lm-content::-webkit-scrollbar-thumb,.lm-modal-body::-webkit-scrollbar-thumb{background:color-mix(in srgb,var(--lm-muted) 55%,transparent);border:2px solid var(--lm-bg);border-radius:6px}
      .lm-breadcrumb{display:flex;gap:8px;align-items:center;margin-bottom:6px;font-size:13px}.lm-breadcrumb button{padding:2px 0;border:0;color:var(--lm-blue)}
      .lm-subnav{display:flex;flex-wrap:wrap;gap:6px;border-bottom:1px solid var(--lm-border);padding:10px 0 16px}.lm-subnav [aria-current=page]{color:var(--lm-blue);border-color:var(--lm-blue);background:rgba(35,103,223,.06)}
      .lm-destinations{display:grid;margin:16px 0}.lan-manager .lm-destination{width:100%;border-width:0 0 1px;border-radius:0;padding:18px 4px;display:flex;align-items:center;justify-content:space-between;text-align:left;gap:16px}.lm-destination strong,.lm-destination small{display:block}.lm-destination small{margin-top:5px}.lm-destination>span:last-child{font-size:24px;color:var(--lm-muted)}
      .lm-selection{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:12px;border:1px solid var(--lm-border);margin:12px 0;border-radius:7px}
      .lm-workspace .lm-row:hover{background:var(--lm-hover)}.lm-workspace .lm-row[data-active=true]{background:var(--lm-selected)}
      .lm-workspace .lm-row[data-dragging=true]{opacity:.55}
      .lm-workspace [data-drop=before]{box-shadow:inset 0 2px var(--lm-blue)}
      .lm-workspace [data-drop=after]{box-shadow:inset 0 -2px var(--lm-blue)}
      .lm-workspace [data-drop=group]{box-shadow:inset 0 0 0 2px var(--lm-blue)}
      .lm-badge{display:inline-block;margin-left:8px;padding:2px 5px;border-radius:4px;background:var(--lm-selected);color:var(--lm-accent);font-size:11px;font-weight:500}
      .lm-identity>img[data-platform-icon]{margin:0}.lm-icon-title{display:flex;align-items:center;gap:7px;min-width:0}.lm-platform-control{display:flex;align-items:center;gap:8px;min-width:0}.lm-platform-control select{flex:1;min-width:0}
      .lm-workspace .lm-head{margin-bottom:8px}
      .lm-detail{grid-column:2/-1;background:rgba(100,120,150,.04);padding:14px;border-radius:7px}.lm-inline{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}.lm-inline input{flex:1;min-width:120px}.lm-inline select{width:auto}
      .lm-account-card,.lm-account-edit{border:1px solid var(--lm-border);border-radius:var(--lm-radius-lg);padding:12px;margin:8px 0;background:var(--lm-surface)}
      .lm-account-card small{display:block;margin-top:4px;overflow-wrap:anywhere;word-break:break-word}.lm-account-login-row{display:flex!important;align-items:flex-start;gap:8px}.lm-account-login-value{min-width:0;flex:1;overflow-wrap:anywhere;word-break:break-word}.lm-account-edit{border-left:3px solid var(--lm-blue)}
      .lm-empty{padding:40px 12px;text-align:center}.lm-file{display:inline-flex;gap:10px;align-items:center;margin:10px 0}.lm-workspace .lm-file input{width:auto;max-width:280px}
      .lm-modal{width:min(760px,calc(100% - 40px));max-width:none;max-height:calc(100dvh - 40px);margin:auto;padding:0;overflow:hidden;color:inherit;background:var(--lm-bg);border:1px solid var(--lm-border);box-shadow:0 12px 48px var(--dsw-alias-bg-mask-1,#0003);border-radius:var(--lm-radius-lg)}
      .lm-modal-head,.lm-modal-foot{flex:none;padding:10px 16px;background:var(--lm-bg)}.lm-modal-head{display:flex;justify-content:space-between;align-items:center;gap:16px;border-bottom:1px solid var(--lm-border)}.lm-modal-head h3{margin:0}.lm-modal-head small{display:block;margin-top:4px;overflow-wrap:anywhere}.lm-modal-foot{border-top:1px solid var(--lm-border)}.lm-modal-foot .lm-actions{justify-content:flex-end}
      .lm-modal-body{flex:1;min-height:0;overflow-y:auto;overscroll-behavior-y:contain;scrollbar-gutter:stable;padding:12px 16px;scroll-padding-block:12px}.lm-modal-body .lm-account-edit:first-child{margin-top:0}.lm-login-detail{display:flex;align-items:flex-start;gap:10px}.lm-login-value{min-width:0;overflow-wrap:anywhere;word-break:break-word}.lm-copy-login{flex:none;border:0;background:none;color:var(--lm-blue);padding:0;cursor:pointer;font:inherit}.lm-copy-login:focus-visible{outline:2px solid var(--lm-blue);outline-offset:2px}
      @keyframes lm-backdrop{from{opacity:0}to{opacity:1}}
      .lm-credential-row{display:flex;align-items:center;flex-wrap:wrap;gap:10px;min-height:38px}.lm-password{flex:1;min-width:70px;overflow-wrap:anywhere;user-select:text}.lan-manager .lm-otp-code{font:600 24px/1.3 Consolas,monospace;letter-spacing:3px;color:var(--lm-blue);border:0;background:transparent;font-variant-numeric:tabular-nums}.lm-secret{font-size:24px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}.lm-busy{position:sticky;top:0;background:var(--lm-bg);padding:8px;border-left:3px solid var(--lm-blue);z-index:5}
      .lm-proxy-facts{display:block;margin:3px 0;color:var(--lm-muted)}
      .lm-toast-layer[hidden]{display:none}
      .lm-toast-layer{position:absolute;z-index:20;top:auto;bottom:12px;left:20px;right:20px;max-height:35%;overflow-y:auto;display:grid;align-content:end;gap:6px;pointer-events:none}.lm-toast{pointer-events:auto;justify-self:end;max-width:min(620px,100%);padding:7px 10px!important;margin:0!important;background:var(--lm-bg);box-shadow:0 3px 12px #0002}.lm-toast-layer .lm-busy{position:static;justify-self:end;padding:6px 10px}
      .lm-workspace button{transition:background var(--lm-duration),transform 100ms}.lm-workspace button:active:not(:disabled){transform:translateY(1px)}.lm-workspace button:disabled{cursor:not-allowed}
      .lm-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
      @container lm-panel (max-width:560px){.lm-shell-header{padding:16px 16px 12px}.lan-manager .lm-tabs{padding:10px 16px}.lm-content{padding:8px 16px 20px}.lm-shell-header h2{font-size:18px}}
      .lm-workspace{background:var(--lm-bg);accent-color:var(--lm-blue)}
      .lm-workspace :is(.lm-tabs,.lm-subnav) button{border-color:transparent;color:var(--lm-muted)}
      .lm-workspace :is(.lm-tabs button[aria-selected=true],.lm-subnav button[aria-current=page]){border-color:transparent;background:var(--lm-selected);color:var(--lm-accent);font-weight:600}
      .lm-workspace .lm-subnav{padding:8px 0;margin-bottom:12px;gap:4px}
      .lm-workspace .lm-header-actions{gap:6px}
      .lm-heading,.lm-crumb-name{min-width:0;overflow-wrap:anywhere}.lm-context{display:flex;align-items:center;flex-wrap:wrap;gap:4px 10px;margin-top:4px}
      .lm-workspace .lm-breadcrumb button{color:var(--lm-accent)}
      .lm-workspace .lm-selection{padding:8px 10px;margin:6px 0 10px;background:var(--lm-selected)}
      .lm-surface{padding:12px 14px;border:1px solid var(--lm-border);border-radius:var(--lm-radius-lg);background:var(--lm-surface)}
      .lm-workspace .lm-summary{display:grid;grid-template-columns:auto minmax(0,1fr);gap:8px 22px;margin:12px 0}.lm-summary dt{color:var(--lm-muted)}.lm-summary dd{margin:0;font-weight:600}
      .lm-workspace .lm-route{padding:9px 12px;border-radius:var(--lm-radius);background:var(--lm-surface);overflow-wrap:anywhere}
      .lm-route span+span::before{content:' → ';padding-inline:4px;color:var(--lm-muted)}
      .lm-network-fields{display:grid;gap:9px;margin:14px 0}.lm-workspace .lm-section-label{margin-top:20px}.lm-network-overview .lm-surface .lm-actions{margin-top:8px}
      .lm-account-page{margin-top:10px}.lm-fingerprint-summary{background:var(--lm-surface);border-radius:var(--lm-radius)}
      .lm-import-steps{list-style:none;display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 4px;padding:0;color:var(--lm-muted);font-size:12px}
      .lm-import-steps li{padding:3px 8px;border-radius:var(--lm-radius)}.lm-import-steps [aria-current=step]{color:var(--lm-accent);background:var(--lm-selected);font-weight:600}
      .lm-import-steps [data-complete=true]::before{content:'✓ ';color:var(--lm-accent)}
      .lm-import-page progress,.lm-import-page input[type=radio]{accent-color:var(--lm-blue)}
      .lm-maintenance-content{overflow-wrap:anywhere}
      @container lm-panel (max-width:510px){
        .lm-workspace .lm-section .lm-grid{grid-template-columns:minmax(0,1fr)}.lm-workspace .lm-file{flex-wrap:wrap;min-width:0}.lm-workspace .lm-file input{max-width:100%}
      }
      @media(max-width:600px){.lm-modal{width:calc(100% - 24px);max-height:calc(100dvh - 24px)}.lm-modal-body,.lm-modal-head,.lm-modal-foot{padding:14px 16px}.lm-modal .lm-grid{grid-template-columns:minmax(0,1fr)}}
      @media(prefers-reduced-motion:reduce){.lm-account-card,.lm-account-edit,.lm-modal[open],.lm-modal::backdrop,.lm-import-page{animation:none}.lm-workspace button{transition:none}}
    `;

    const WINDOW_CSS = `
      .bw-window {
        --bw-brand:var(--dsw-alias-button-info-fill,light-dark(#456bee,#7894ff));
        --bw-text:var(--dsw-alias-label-primary,light-dark(#202329,#edf0f5));
        --bw-dim:var(--dsw-alias-label-secondary,light-dark(#69717e,#a9b0c0));
        --bw-line:light-dark(#e9ebf0,#ffffff17);
        --bw-soft:light-dark(#f7f8fa,#ffffff07);
        --bw-hover:light-dark(#eff1f5,#ffffff0c);
        --bw-selected:color-mix(in srgb,var(--bw-brand) 10%,var(--lm-bg));
        --bw-hit:color-mix(in srgb,var(--bw-brand) 82%,light-dark(#152768,white));
        --lm-border:light-dark(#e1e4eb,#ffffff24);--lm-muted:var(--bw-dim);--lm-accent:var(--bw-hit);
        --lm-blue:var(--bw-brand);--lm-selected:var(--bw-selected);--lm-hover:var(--bw-hover);
        --bw-sidebar:clamp(196px,18.5vw,254px);--bw-gap:clamp(18px,2.2vw,32px);
        color:var(--bw-text);isolation:isolate;position:relative;text-rendering:optimizeLegibility;
      }
      .bw-window[data-window=true]{border:1px solid light-dark(#dadde4,#ffffff24);border-radius:14px}
      .bw-window :is(input,textarea,button,progress){appearance:none;-webkit-appearance:none}
      .bw-window :is(button,summary){user-select:none}
      .bw-window svg{display:block;flex:none}
      .bw-window button{font-size:13px;line-height:1.45;border-radius:8px;font-weight:500}
      .bw-window button:disabled{cursor:default}
      .bw-window button.lm-primary{font-weight:550;background:var(--bw-brand);border-color:var(--bw-brand);color:#fff}
      .bw-window :is(.bw-icon,.bw-window-controls button){
        display:inline-flex;align-items:center;justify-content:center;padding:0;border:0;
        color:var(--bw-dim);height:30px;width:30px;flex:none;
      }
      .bw-window .bw-icon:hover:not(:disabled){color:var(--bw-text)}
      .bw-window .bw-titlebar{
        display:flex;align-items:center;min-height:59px;flex:none;gap:16px;padding:0 16px 0 0;
        border-bottom:1px solid var(--bw-line);user-select:none;touch-action:none;
      }
      .bw-brand{width:var(--bw-sidebar);padding-left:23px;display:flex;align-items:center;gap:10px;white-space:nowrap}
      .bw-brand img{flex:none;margin:0;pointer-events:none}
      .bw-brand strong{font-size:16px;letter-spacing:.1px;font-weight:650}
      .bw-titlebar .lm-tabs{
        display:flex;flex:1;gap:4px;overflow:visible;align-items:center;margin:0;padding:0;
        white-space:nowrap;min-width:0;border:0;
      }
      .bw-titlebar .lm-tabs button{border:none;height:34px;padding:0 16px;color:var(--bw-dim);font-size:14px}
      .bw-titlebar .lm-tabs button[aria-selected=true]{font-weight:600;color:var(--bw-hit);background:var(--bw-selected)}
      .bw-window-controls{display:flex;gap:4px;align-items:center;margin-left:auto}
      .bw-window .bw-window-controls button:last-child:hover:not(:disabled){background:light-dark(#ffe6e6,#5e2c32);color:var(--lm-danger)}
      .bw-body,.bw-main{display:flex;min-height:0;min-width:0;flex:1}
      .bw-main{flex-direction:column;position:relative;overflow:hidden}
      .bw-sidebar{
        width:var(--bw-sidebar);flex:none;min-height:0;display:flex;flex-direction:column;
        background:var(--bw-soft);border-right:1px solid var(--bw-line);padding:18px 10px 0;user-select:none;
      }
      .bw-scopes{display:grid;gap:3px;padding-bottom:16px;border-bottom:1px solid var(--bw-line)}
      .bw-window .bw-scopes button,.bw-window .bw-group-label{
        display:flex;align-items:center;gap:10px;min-width:0;border:0;text-align:left;padding:0 12px;height:38px;font-size:14px;
      }
      .bw-window :is(.bw-scopes button[aria-current=page],.bw-branch[data-active=true]){color:var(--bw-hit);background:var(--bw-selected)}
      .bw-scopes button[aria-current] span,.bw-branch[data-active=true] .bw-group-label{font-weight:600}
      .bw-sidebar small{margin-left:auto;font-size:12px;font-variant-numeric:tabular-nums}
      .bw-sidebar [aria-current] small{color:inherit}
      .bw-groups-label{display:flex;align-items:center;padding:14px 0 8px 12px;color:var(--bw-dim)}
      .bw-groups-label strong{font-size:12px;font-weight:550;margin-right:auto}
      .bw-sidebar button.bw-icon{height:26px;width:26px;border-radius:6px}
      .bw-tree{flex:1;overflow-y:auto;overflow-x:hidden;min-height:0;overscroll-behavior:contain}
      .bw-branch{border-radius:8px;display:flex;align-items:center;height:36px;margin-bottom:2px;position:relative}
      .bw-window .bw-branch:hover,.bw-window .bw-branch:has([aria-expanded=true].bw-more){background:var(--bw-hover)}
      .bw-window .bw-resize{
        position:absolute;right:2px;bottom:2px;width:17px;height:17px;z-index:44;padding:0;border:0;cursor:nwse-resize;touch-action:none;
        background:repeating-linear-gradient(135deg,transparent 0 3px,var(--lm-border) 3px 5px);clip-path:polygon(0 100%,100% 0,100% 100%);
      }
      .bw-window .bw-resize:hover:not(:disabled){background:repeating-linear-gradient(135deg,transparent 0 3px,var(--bw-dim) 3px 5px)}
      .bw-window .bw-group-label{flex:1;padding:0 11px 0 0;height:100%;font-size:13px;gap:8px}
      .bw-window .bw-branch .bw-group-label:hover:not(:disabled){background:transparent}
      .bw-branch .bw-twisty{width:22px;height:100%;display:grid;place-items:center;flex:none;padding:0;border:0;color:var(--bw-dim)}
      .bw-branch[data-depth="2"]{padding-left:22px}
      .bw-branch[data-depth="2"]::before{content:'';position:absolute;left:29px;top:-2px;bottom:0;width:1px;background:var(--lm-border)}
      .bw-branch[data-depth="2"]:last-child::before{bottom:50%}
      .bw-branch[data-depth="2"]::after{content:'';position:absolute;left:29px;top:50%;height:1px;width:8px;background:var(--lm-border)}
      .bw-branch .bw-more{opacity:0;position:absolute;right:3px}
      .bw-branch:is(:hover,:focus-within,:has(.bw-more[aria-expanded=true])) .bw-more{opacity:1}
      .bw-branch:is(:hover,:focus-within,:has(.bw-more[aria-expanded=true])) small{visibility:hidden}
      .bw-branch .bw-group-label span,.bw-parent span,.bw-section-title h2,.bw-table :is(.bw-env-name,.bw-identity small,.bw-group-cell,.bw-proxy-cell){
        display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;
      }
      .bw-tree .bw-first-group{display:flex;align-items:center;gap:9px;width:100%;padding:9px 12px;border:0;color:var(--bw-dim)}
      .bw-connection{height:54px;flex:none;display:flex;align-items:center;gap:9px;padding:0 12px;color:var(--bw-dim);font-size:12px}
      .bw-connection i,.bw-window .lan-env-sidebar-dot{display:inline-block;width:7px;height:7px;flex:none;border-radius:50%;background:light-dark(#bbc1ca,#79818e)}
      .bw-connection[data-ready=true] i,.bw-window .lan-env-sidebar-dot[data-state=running]{background:#21b274}
      .bw-window .lan-env-sidebar-dot[data-state=network-error]{background:#e98338}
      .bw-window .lan-env-sidebar-dot:is([data-state=agent-running],[data-state=agent-complete]){background:var(--bw-brand)}
      .bw-window[data-catalog=true] .lm-content{padding:0;display:flex;flex-direction:column;scrollbar-gutter:auto;overflow:hidden}
      .bw-catalog{display:flex;flex-direction:column;min-height:0;min-width:0;flex:1;padding:0 var(--bw-gap)}
      .bw-list-head,.bw-section-title,.bw-parent,.bw-head-actions,.bw-tools,.bw-selection,.bw-filters,.bw-search,.bw-row-choice,.bw-row-title,
      .bw-row-actions,.bw-row-state,.bw-pagination,.bw-saved-draft{display:flex;align-items:center;gap:8px;min-width:0}
      .bw-list-head{padding:23px 0 18px;flex:none}
      .bw-section-title{flex:1;gap:10px}
      .bw-section-title h2{margin:0;font-weight:640;font-size:21px}
      .bw-section-title small{background:var(--bw-soft);font-size:12px;border-radius:7px;padding:2px 7px;font-weight:550}
      .bw-section-title .bw-parent{min-width:0;max-width:48%;font-size:16px;color:var(--bw-dim);padding:3px;border:0}
      .bw-head-actions,.bw-tools{flex:none;gap:10px}
      .bw-window :is(.bw-head-actions button,.bw-tools>button,.bw-file,.bw-close-env,.bw-power,.bw-select){
        display:inline-flex;justify-content:center;align-items:center;gap:7px;white-space:nowrap;
      }
      .bw-head-actions button{height:36px;padding:0 15px}
      .bw-tools{margin-bottom:16px}
      .bw-search{
        flex:1;height:36px;max-width:440px;border:1px solid var(--lm-border);border-radius:9px;padding:0 10px;margin-right:auto;
        color:var(--bw-dim);background:var(--lm-bg);
      }
      .bw-search:focus-within{box-shadow:0 0 0 3px var(--bw-selected);border-color:var(--bw-brand)}
      .bw-window .bw-search input[type=search]{background:transparent;border:0;outline:none;box-shadow:none;padding:0;min-width:0;flex:1;font-size:13px;color:var(--bw-text)}
      .bw-window :is(input,textarea)::placeholder{color:color-mix(in srgb,var(--bw-dim) 76%,transparent)}
      .bw-search kbd{line-height:18px;font-family:inherit;font-size:11px;border:1px solid var(--bw-line);padding:0 5px;border-radius:4px;white-space:nowrap;color:var(--bw-dim)}
      .bw-tools>button{height:36px}
      .bw-tools button.bw-icon{width:36px;height:36px;border:1px solid var(--lm-border)}
      .bw-tools button:is([aria-expanded=true],[data-selected=true]){background:var(--bw-selected);color:var(--bw-hit);border-color:transparent}
      .bw-filters,.bw-selection,.bw-saved-draft{flex-wrap:wrap;gap:10px;padding:10px 12px;border-radius:9px;margin:0 0 12px;background:var(--bw-soft)}
      .bw-filters label.lm-field,.bw-pagination label.lm-field{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--bw-dim)}
      .bw-selection,.bw-saved-draft{background:var(--bw-selected);font-size:13px;color:var(--bw-hit)}
      .bw-selection .lm-actions{margin-left:auto;gap:4px}
      .bw-window :is(.bw-selection,.bw-saved-draft) button{border:none;padding:4px 8px}
      .bw-saved-draft{margin:12px var(--bw-gap) 0}
      .bw-saved-draft span{margin-right:auto}
      .bw-table{position:relative;min-height:0;overflow-y:auto;overflow-x:hidden;flex:1;overscroll-behavior:contain}
      .bw-window .bw-table .bw-line{
        display:grid;grid-template-columns:40px minmax(140px,1.55fr) minmax(96px,1fr) minmax(88px,.9fr) minmax(104px,.84fr) 172px;
        gap:14px;align-items:center;padding:9px 14px;min-height:65px;border-bottom:1px solid var(--bw-line);font-size:13px;
      }
      .bw-window .bw-table .bw-table-head{position:sticky;top:0;z-index:1;background:light-dark(#f6f7f9,#282b30);min-height:39px;border-radius:8px;border-bottom:0;font-size:12px;color:var(--bw-dim)}
      .bw-row-choice{gap:3px}
      .bw-row-choice button.bw-grip{width:20px;height:26px;cursor:grab;opacity:.42}
      .bw-row-choice button.bw-grip:hover{opacity:1}
      .bw-window .bw-table .lm-row[data-active=true]{background:color-mix(in srgb,var(--bw-brand) 4%,var(--lm-bg))}
      .bw-window .bw-table .lm-row:hover{background:var(--bw-soft)}
      .bw-window .bw-table .lm-row:has(input:checked){background:var(--bw-selected)}
      .bw-identity,.bw-row-title{min-width:0}
      .bw-window .bw-table .bw-env-name{font-size:14px;font-weight:580;padding:0;border:0;line-height:1.6;text-align:left}
      .bw-window .bw-table .bw-env-name:hover:not(:disabled){color:var(--bw-hit);background:none}
      .bw-identity small{font-size:12px;margin-top:2px;line-height:1.4;font-variant-numeric:tabular-nums}
      .bw-current{color:var(--bw-hit);padding:1px 5px;font-size:11px;border-radius:5px;white-space:nowrap;background:var(--bw-selected)}
      .bw-table button.bw-group-cell{padding:6px 0;text-align:left;border:0;font-size:13px;font-weight:400}
      .bw-window .bw-table .bw-group-cell:hover:not(:disabled){background:none;color:var(--bw-hit)}
      .bw-row-state{flex-wrap:wrap;gap:3px}
      .bw-row-state small{font-size:11px;color:var(--lm-danger)}
      .bw-window .lan-runtime-indicator{display:inline-flex;align-items:center;gap:7px;min-width:0;font-size:12px;line-height:1.45;color:var(--bw-dim)}
      .bw-window .lan-runtime-indicator[data-state=running]{color:light-dark(#087d53,#60d6a3)}
      .bw-window .lan-runtime-indicator[data-state=network-error]{color:light-dark(#ad5012,#ffb56b)}
      .bw-window .lan-runtime-indicator[data-state^=agent]{color:var(--bw-hit)}
      .bw-row-actions{display:grid;grid-template-columns:30px 76px 58px;justify-content:end;gap:4px}
      .bw-action-label{padding-left:12px}
      .bw-row-actions .bw-open{color:var(--bw-hit);border:1px solid color-mix(in srgb,var(--bw-brand) 20%,transparent);background:var(--lm-bg);padding:5px 6px;font-weight:550}
      .bw-row-actions .bw-open:hover:not(:disabled){background:var(--bw-selected)}
      .bw-window .bw-power{border:0;background:transparent;font-size:12px;gap:4px;padding:6px 2px;color:var(--bw-dim)}
      .bw-window :is(.bw-close-env,.bw-power):hover:not(:disabled){background:light-dark(#fff2f2,#54252b);color:var(--lm-danger)}
      .bw-pagination{flex:none;min-height:55px;gap:18px;border-top:1px solid var(--bw-line);font-size:12px}
      .bw-pagination>small{margin-right:auto;font-size:12px}
      .bw-pagination button{padding:4px 10px;font-size:12px}
      .bw-empty{display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;min-height:95%;padding:22px}
      .bw-empty>span{display:grid;place-items:center;width:60px;height:60px;background:var(--bw-selected);color:var(--bw-hit);border-radius:17px;margin-bottom:18px}
      .bw-empty h3{font-size:17px;margin:0}
      .bw-empty p{color:var(--bw-dim);margin:8px 0 20px}
      .bw-window :is(input[type=checkbox],input[type=radio]){
        appearance:none;display:inline-grid;place-content:center;flex:none;width:16px;height:16px;min-height:0;margin:0;
        cursor:pointer;vertical-align:middle;border:1.4px solid light-dark(#c1c6d1,#767f90);
        background:var(--lm-bg);border-radius:5px;transition:background .12s,border-color .12s;
      }
      .bw-window input[type=radio]{border-radius:50%;padding:0}
      .bw-window :is(input[type=checkbox],input[type=radio]):hover{border-color:var(--bw-brand)}
      .bw-window :is(input[type=checkbox],input[type=radio]):is(:checked,:indeterminate){border-color:var(--bw-brand);background:var(--bw-brand)}
      .bw-window input[type=checkbox]:checked::after{content:'';width:8px;height:4px;border:solid white;border-width:0 0 2px 2px;transform:translateY(-1px) rotate(-45deg)}
      .bw-window input[type=checkbox]:indeterminate::after{content:'';width:8px;height:2px;background:#fff;border-radius:1px}
      .bw-window input[type=radio]:checked::after{content:'';width:6px;height:6px;background:#fff;border-radius:50%}
      .bw-window input::-webkit-search-cancel-button,.bw-window input::-webkit-inner-spin-button,.bw-window input::-webkit-outer-spin-button{appearance:none;display:none}
      .bw-window input::-ms-reveal{display:none}
      .bw-window textarea{resize:vertical;min-height:82px;line-height:1.65}
      .bw-window :is(input,textarea,button.bw-select){font-size:14px}
      .bw-window :is(input:not([type=checkbox],[type=radio]),textarea,button.bw-select){padding:9px 12px;border-radius:8px}
      .bw-window :is(input:not([type=checkbox],[type=radio]),textarea,button.bw-select):focus-visible{
        box-shadow:0 0 0 3px var(--bw-selected);border-color:var(--bw-brand);outline:none;
      }
      .bw-window button.bw-select{text-align:left;font-weight:400;min-width:0;justify-content:space-between;overflow:hidden;color:var(--bw-text)}
      .bw-select span{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .bw-select svg{color:var(--bw-dim)}
      .bw-window :is(.bw-tools,.bw-pagination,.bw-filters) button.bw-select{font-size:13px;padding:6px 11px}
      .bw-window .bw-pagination button.bw-select{font-size:12px;padding:4px 9px}
      .bw-window .lm-platform-control button.bw-select{flex:1}
      .bw-window .lm-inline .bw-select{max-width:48%}
      .bw-window .lm-import-result-tools .bw-select{max-width:190px}
      .bw-window :is(.bw-pop,.bw-dialog){box-shadow:0 16px 44px #111a3021,0 3px 12px #111a300c}
      .bw-window .bw-pop{
        display:flex;flex-direction:column;gap:2px;position:fixed;z-index:150;padding:5px;background:var(--lm-bg);overflow:auto;
        border:1px solid var(--lm-border);border-radius:12px;overscroll-behavior:contain;
        min-width:124px;max-width:min(480px,calc(100vw - 20px));
      }
      .bw-pop button{border:0;flex:none;display:flex;align-items:center;justify-content:space-between;gap:10px;text-align:left;min-height:34px;padding:7px 10px;overflow-wrap:anywhere}
      .bw-pop button[aria-selected=true]{color:var(--bw-hit);background:var(--bw-selected)}
      .bw-pop .bw-pop-search{position:sticky;top:-5px;padding:4px;background:var(--lm-bg)}
      .bw-pop .bw-pop-search input[type=search]{padding:7px 9px;font-size:13px}
      .bw-pop-empty{text-align:center;padding:12px;font-size:13px;color:var(--bw-dim)}
      .bw-window .bw-tip{position:fixed;pointer-events:none;max-width:min(360px,90vw);z-index:180;font-size:12px;
        padding:5px 9px;border-radius:7px;background:light-dark(#2d3038,#f2f4f8);color:light-dark(#fff,#272b32);overflow-wrap:anywhere;box-shadow:0 4px 15px #0001}
      .bw-window .bw-backdrop{position:absolute;inset:0;z-index:60;display:flex;background:#1016234d;animation:lm-backdrop .14s ease-out}
      .bw-window .bw-backdrop:has(.bw-confirm-text){z-index:90}
      .bw-window .bw-dialog{display:flex;flex-direction:column;outline:none;max-height:calc(100% - 52px);border-radius:16px;animation:lm-enter .16s ease-out}
      .bw-window .bw-dialog:has(.bw-confirm-text),.bw-window .bw-dialog:has(>.lm-modal-body>.lm-field:first-child){width:min(440px,calc(100vw - 44px))}
      .bw-dialog .lm-modal-head{padding:18px 20px 12px;border:0}
      .bw-dialog .lm-modal-head h3{font-size:17px;overflow-wrap:anywhere;line-height:1.5}
      .bw-dialog .lm-modal-body{padding:6px 20px 20px;scrollbar-gutter:auto;line-height:1.65;overflow-wrap:anywhere}
      .bw-dialog .lm-modal-body>label+label{margin-top:14px}
      .bw-dialog .lm-modal-foot{display:flex;justify-content:flex-end;border-color:var(--bw-line);padding:14px 20px}
      .bw-dialog .lm-modal-foot button{min-width:74px}
      .bw-dialog p.bw-confirm-text{margin:0 0 8px;font-size:14px}
      .bw-dialog .bw-close-list{padding:10px;background:var(--bw-soft);border-radius:8px;list-style:none;max-height:164px;overflow-y:auto}
      .bw-close-list li{display:flex;gap:8px;align-items:center;justify-content:space-between;padding:4px}
      .bw-drop{border:1px dashed var(--lm-border);border-radius:14px;display:grid;justify-items:center;gap:14px;padding:18px;background:var(--bw-soft)}
      .bw-drop textarea{background:var(--lm-bg)}
      .bw-window .lm-toast-layer{position:fixed;top:60px;bottom:auto;left:15%;right:15%;max-height:32%;padding:10px}
      .bw-window .lm-toast-layer .lm-toast{justify-self:center;font-size:13px;display:flex;align-items:center;gap:9px;border-radius:10px;line-height:1.5}
      .bw-window .lm-toast .bw-icon{width:22px;height:22px}
      .bw-window .lm-content:focus-visible{outline:none}
      .bw-window .bw-page-header{padding:20px var(--bw-gap) 12px;border:0}
      .bw-window .bw-page-header .lm-head{margin:0;gap:12px}
      .bw-page-header .lm-heading{flex:1}
      .bw-page-header .lm-heading h2{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .bw-page-header .lm-heading .lm-context{font-size:12px}
      .bw-window[data-catalog=false] .lm-content{padding:6px var(--bw-gap) 24px;scrollbar-gutter:auto}
      .bw-window .lm-content form[data-editor-section]{display:grid;grid-template-columns:minmax(150px,18%) minmax(0,1fr);gap:16px 32px;min-height:100%;grid-template-rows:auto 1fr auto;align-items:start}
      .bw-window form[data-editor-section]>.lm-subnav{
        grid-column:1;grid-row:1/3;display:grid;gap:5px;padding:6px 0;align-content:start;position:sticky;top:6px;
        border-bottom:0;background:var(--lm-bg);margin:0;
      }
      .bw-window form[data-editor-section]>.lm-subnav button{text-align:left;border:0;padding:11px 15px;font-size:14px}
      .bw-window form[data-editor-section]>.lm-section{grid-row:2;grid-column:2;min-width:0;padding:8px 0 0}
      .bw-window form[data-editor-section]>.lm-section h3{font-size:16px}
      .bw-window form[data-editor-section]>.lm-notice{grid-column:2;margin:0}
      .bw-window form[data-editor-section]>.lm-section:first-of-type{grid-row:1/3}
      .bw-window form[data-editor-section] .lm-grid{gap:19px 22px}
      .bw-window form[data-editor-section] .lm-network-fields{grid-template-columns:repeat(2,minmax(0,1fr));gap:16px 20px}
      .bw-window .lm-network-fields>:not(.lm-field){grid-column:1/-1}
      .bw-window .lm-field{gap:7px;align-content:start}
      .bw-window .lm-field>span{font-size:13px;font-weight:500}
      .bw-basic textarea{min-height:106px}
      .bw-config-summary{display:flex;align-items:center;gap:10px;justify-content:space-between;flex-wrap:wrap;margin-top:16px;font-size:13px}
      .bw-config-summary p{margin:0}
      .bw-window form[data-editor-section]>.lm-savebar{
        z-index:5;grid-column:1/-1;grid-row:3;align-self:end;margin-top:12px;padding:16px 0 8px;bottom:-16px;
        border-top:1px solid var(--bw-line);box-shadow:0 8px 0 0 var(--lm-bg);
      }
      .bw-window .lm-actions{gap:8px}
      .bw-window .lm-content .lm-account-page>.lm-field{max-width:480px;margin-bottom:24px}
      .bw-window .lm-section{border-color:var(--bw-line)}
      .bw-window .lm-section:first-child{border-top:none}
      .bw-window .lm-surface,.bw-window .lm-account-edit,.bw-window .lm-account-card{background:var(--bw-soft);border-color:var(--bw-line);padding:18px}
      .bw-window .lm-destinations{gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(294px,100%),1fr))}
      .bw-window button.lm-destination{border:1px solid var(--bw-line);background:var(--bw-soft);border-radius:12px;padding:19px}
      .bw-window .lm-summary{gap:13px 24px}
      .bw-window .bw-overview{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));padding-block:4px}
      .bw-window .bw-overview-block{border:1px solid var(--bw-line);padding:20px;border-radius:12px;min-width:0}
      .bw-window .bw-overview-block h3{margin-bottom:16px}
      .bw-window .bw-overview-block dl{grid-template-columns:94px minmax(0,1fr);gap:14px;font-size:13px;margin:0}
      .bw-window .bw-overview-block dd{font-weight:500;white-space:pre-wrap;overflow-wrap:anywhere}
      .bw-window summary{list-style:none;cursor:pointer}
      .bw-window summary::before{content:'';display:inline-block;width:6px;height:6px;margin-right:10px;vertical-align:2px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(-45deg)}
      .bw-window details[open]>summary::before{transform:rotate(45deg)}
      .bw-window progress{appearance:none;border:none;height:6px;border-radius:8px;overflow:hidden;background:var(--bw-soft)}
      .bw-window progress::-webkit-progress-bar{background:var(--bw-soft)}
      .bw-window progress::-webkit-progress-value{background:var(--bw-brand);border-radius:8px}
      .bw-window ::-webkit-scrollbar{width:7px;height:7px}
      .bw-window ::-webkit-scrollbar-track{background:transparent}
      .bw-window ::-webkit-scrollbar-thumb{background:color-mix(in srgb,var(--bw-dim) 30%,transparent);border-radius:12px}
      .bw-main{container:bw-main / inline-size}
      .bw-account-context{display:flex;flex-wrap:wrap;align-items:end;gap:10px;padding:18px;margin-bottom:24px;background:var(--bw-soft);border-radius:12px}
      .bw-account-context .lm-field{flex:1;min-width:210px;max-width:480px;margin:0}
      .bw-account-context .lan-runtime-indicator{align-self:end;min-height:38px;margin:0 auto 0 6px}
      .bw-window .bw-account-context :is(.bw-select,.bw-close-env){background:var(--lm-bg)}
      .bw-window .bw-account-empty{min-height:min(315px,45vh)}
      .bw-window .bw-network-head{margin-bottom:20px;flex-wrap:wrap}
      .bw-network .bw-tools{gap:12px;flex-wrap:wrap;margin:0 0 15px;align-items:center;display:flex}
      .bw-network .bw-tools .bw-search{min-width:214px}
      .bw-network .bw-route-row{
        display:grid;align-items:center;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr) minmax(0,.8fr) minmax(150px,.9fr) 112px;
        gap:14px;min-height:60px;border-bottom:1px solid var(--bw-line);padding:8px 15px
      }
      .bw-route-row .bw-identity,.bw-route-row .bw-identity>*,.bw-route-row>span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .bw-route-row .bw-identity{display:grid;gap:2px}
      .bw-route-row .bw-identity strong{font-size:14px;font-weight:500}
      .bw-route-row>span:nth-child(4),.bw-route-row small{font-size:12px;color:var(--bw-dim)}
      .bw-route-row>span[data-status=success]{color:light-dark(#168562,#44cc9a)}
      .bw-route-row>span:is([data-status=failed],[data-status=mismatch]){color:var(--lm-danger)}
      .bw-network .bw-route-head{min-height:38px;background:var(--bw-soft);color:var(--bw-dim);border:none;border-radius:9px;font-size:12px}
      .bw-network .bw-route-row:not(.bw-route-head):hover{background:var(--bw-soft)}
      .bw-route-row .lm-actions{margin:0}
      .bw-route-row .lm-actions button:not(.bw-icon){padding:4px 13px;font-size:13px}
      @container bw-main (max-width:800px){
        .bw-network .bw-route-row{grid-template-columns:minmax(0,1.3fr) minmax(0,1fr) minmax(85px,.75fr) 100px;gap:9px;padding-inline:9px}
        .bw-route-row>span:nth-child(4){display:none}
      }
      @container bw-main (max-width:540px){
        .bw-network .bw-route-row{grid-template-columns:minmax(0,1fr) minmax(82px,.7fr) 96px}
        .bw-route-row>span:nth-child(2){display:none}
      }
      @container bw-main (max-width:850px){
        .bw-window .bw-table .bw-line{grid-template-columns:36px minmax(136px,1fr) minmax(96px,.65fr) minmax(95px,.6fr) 166px;gap:10px;padding-inline:10px}
        .bw-window .bw-line .bw-proxy-cell{display:none}
        .bw-window .lm-toast-layer:not(:empty){position:static;display:flex;flex-direction:column;align-items:stretch;max-height:100px;flex:none;padding:3px var(--bw-gap)}
        .bw-window .lm-toast-layer .lm-toast{align-self:stretch;justify-content:space-between;max-width:100%;box-shadow:none}
        .bw-head-actions button{padding-inline:12px}
        .bw-window .lm-content form[data-editor-section]{gap:12px 22px;grid-template-columns:142px minmax(0,1fr)}
        .bw-window form[data-editor-section] .lm-grid{gap:15px}
      }
      @container bw-main (max-width:665px){
        .bw-window .bw-table .bw-line{grid-template-columns:35px minmax(112px,1fr) 102px 158px;gap:8px;padding-inline:9px}
        .bw-window .bw-line .bw-group-cell,.bw-search kbd{display:none}
        .bw-window .bw-head-actions button{padding-inline:10px;font-size:12px}
        .bw-window .bw-tools{gap:7px}
        .bw-window .bw-tools .bw-select>svg:first-child{display:none}
        .bw-window .bw-page-header .lm-head{flex-wrap:wrap}
        .bw-window .bw-page-header .lm-header-actions{flex-wrap:wrap;flex-basis:100%}
        .bw-window .bw-row-actions{grid-template-columns:28px 70px 54px;gap:3px}
        .bw-window .lm-content form[data-editor-section]{display:flex;flex-direction:column;align-items:stretch}
        .bw-window form[data-editor-section]>.lm-subnav{display:flex;position:static}
        .bw-window form[data-editor-section]>.lm-savebar{align-self:stretch;margin-top:auto}
        .bw-window form[data-editor-section]>.lm-section{flex:1}
        .bw-section-title h2{font-size:18px}
      }
      @container bw-main (max-width:505px){
        .bw-window .bw-table .bw-line{grid-template-columns:24px minmax(0,1fr) 134px;gap:3px;padding:7px 5px;min-height:32px}
        .bw-window .bw-table .bw-line .bw-row-state{grid-column:2}
        .bw-window .bw-table .bw-line .bw-row-actions{grid-column:3;grid-row:1/3;grid-template-columns:28px 68px 30px}
        .bw-window .bw-power span,.bw-window .bw-table-head .bw-row-state,.bw-window .bw-row-choice .bw-grip,
        .bw-window .bw-head-actions button:first-child span,.bw-window .bw-section-title .bw-parent{display:none}
        .bw-window .bw-tools{display:grid;grid-template-columns:1fr 1.4fr auto;margin-bottom:9px}
        .bw-window .bw-search{grid-column:1/-1;width:100%;max-width:none}
        .bw-pagination{flex-wrap:wrap;gap:6px;justify-content:space-between}
        .bw-pagination>small{display:none}
        .bw-window .bw-list-head{padding:14px 0 12px;gap:5px}
        .bw-window .bw-head-actions{gap:5px}
        .bw-window form[data-editor-section] :is(.lm-grid,.lm-network-fields){grid-template-columns:minmax(0,1fr)}
      }
      @container lm-panel (max-width:820px){
        .bw-titlebar .bw-brand{width:auto;padding-left:16px}
        .bw-window .bw-titlebar{gap:10px;padding-right:10px;min-height:51px}
        .bw-window .bw-titlebar .lm-tabs{gap:2px}
        .bw-titlebar .lm-tabs button{font-size:13px;padding:0 9px}
        .bw-window .bw-sidebar{width:178px}
      }
      @container lm-panel (max-width:650px){
        .bw-window .bw-body{position:relative}
        .bw-window .bw-main::after{content:none}
        .bw-window[data-groups=true] .bw-main::after{content:'';position:absolute;inset:0;background:#10162333;z-index:30}
        .bw-window .bw-sidebar{position:absolute;background:var(--lm-bg);width:210px;inset:0 auto 0 0;z-index:35;box-shadow:6px 0 24px #0001}
        .bw-window .bw-titlebar .bw-brand strong{display:none}
        .bw-window .bw-titlebar .lm-tabs{overflow-x:auto;min-width:0}
        .bw-window .bw-titlebar .lm-tabs button{padding-inline:7px}
        .bw-window .bw-titlebar .bw-brand{padding-left:12px}
        .bw-window .bw-titlebar .bw-window-controls{gap:0}
        .bw-window .bw-page-header .lm-head{flex-wrap:wrap}
      }
      @container lm-panel (max-width:510px){
        .bw-window .bw-titlebar .bw-brand{display:none}
        .bw-window .bw-titlebar{padding:0 8px}
      }
      @media(prefers-reduced-motion:reduce){.bw-window *{animation:none!important;transition:none!important}}
    `;

    // The row's glyph: rendered inside the nav button, so it must be a small square icon.
    function LanGlyph({ size = 18 }) {
      return h(
        'svg',
        { width: size, height: size, viewBox: '0 0 20 20', 'aria-hidden': 'true',
          style: { display: 'block' } },
        h('path', {
          d: 'M3 4.5h14v9H3zM7 16.5h6',
          fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinejoin: 'round',
        }),
      );
    }

    const scopeEvents = new EventTarget();

    // A session-scoped slot, never the currently visible browser environment.
    // The bridge persists the grant and checks it again for every browser step.
    function EnvScopePicker({ sessionId }) {
      const [data, setData] = React.useState(null);
      const [error, setError] = React.useState('');
      const [open, setOpen] = React.useState(false);
      const [busy, setBusy] = React.useState(false);
      const [query, setQuery] = React.useState('');
      const anchor = React.useRef(null);
      const menu = React.useRef(null);
      const live = React.useRef(true);
      const requestSeq = React.useRef(0);
      const refresh = React.useCallback(async () => {
        const seq = ++requestSeq.current;
        try {
          const reply = await call('/v1/lan/session-scope', { session_id: sessionId });
          if (reply.ok !== true) throw new Error(reply.error || '环境列表不可用');
          if (live.current && seq === requestSeq.current) { setData(reply); setError(''); }
        } catch (err) {
          if (live.current && seq === requestSeq.current) setError(String(err.message || err));
        }
      }, [sessionId]);
      React.useEffect(() => {
        live.current = true;
        refresh();
        const onChange = (event) => { if (event.detail === sessionId) refresh(); };
        scopeEvents.addEventListener('changed', onChange);
        return () => { live.current = false; scopeEvents.removeEventListener('changed', onChange); };
      }, [refresh, sessionId]);
      React.useEffect(() => {
        if (!open) return;
        refresh();
        const popup = menu.current;
        const place = () => {
          const rect = anchor.current?.getBoundingClientRect();
          if (!rect || !popup) return;
          const width = Math.min(320, Math.max(0, innerWidth - 24));
          const below = Math.max(0, innerHeight - rect.bottom - 18);
          const above = Math.max(0, rect.top - 18);
          Object.assign(popup.style, { width: `${width}px`,
            maxHeight: `${Math.min(420, Math.max(below, above))}px`,
            left: `${Math.max(12, Math.min(rect.left, innerWidth - width - 12))}px` });
          // Measure the shown popover, not its maximum height: filtered/short
          // lists should stay beside the trigger and long lists must fit.
          const height = popup.getBoundingClientRect().height;
          const opensBelow = below >= height || below >= above;
          const top = opensBelow ? rect.bottom + 6 : rect.top - height - 6;
          popup.dataset.lanPlacement = opensBelow ? 'below' : 'above';
          popup.style.top = `${Math.max(12, Math.min(top, innerHeight - height - 12))}px`;
        };
        popup?.showPopover();
        place();
        popup?.querySelector('input[type="search"]')?.focus({ preventScroll: true });
        const resize = new ResizeObserver(place);
        if (popup) resize.observe(popup);
        if (anchor.current) resize.observe(anchor.current);
        const scroll = event => { if (!popup?.contains(event.target)) place(); };
        const outside = (event) => {
          if (!popup?.contains(event.target) && !anchor.current?.contains(event.target)) setOpen(false);
        };
        const escape = (event) => {
          if (event.key === 'Escape') { event.stopPropagation(); setOpen(false); anchor.current?.focus(); }
        };
        document.addEventListener('pointerdown', outside, true);
        document.addEventListener('keydown', escape, true);
        document.addEventListener('scroll', scroll, true);
        addEventListener('resize', place);
        return () => {
          resize.disconnect();
          popup?.hidePopover();
          document.removeEventListener('pointerdown', outside, true);
          document.removeEventListener('keydown', escape, true);
          document.removeEventListener('scroll', scroll, true);
          removeEventListener('resize', place);
        };
      }, [open, refresh]);
      const save = async (envIds) => {
        setBusy(true);
        ++requestSeq.current;
        try {
          const reply = await call('/v1/lan/session-scope', { session_id: sessionId, env_ids: envIds });
          if (reply.ok !== true) throw new Error(reply.error || '保存失败');
          if (live.current) { setData(reply); setError(''); }
          scopeEvents.dispatchEvent(new CustomEvent('changed', { detail: sessionId }));
        } catch (err) {
          if (live.current) setError(`未保存：${err.message || err}`);
        } finally { if (live.current) setBusy(false); }
      };
      const selected = data?.env_ids || [];
      const envs = data?.envs || [];
      const selectedEnv = envs.find(env => env.env_id === selected[0]);
      const label = selected.length === 0 ? '浏览器环境' :
        selected.length === 1 ? selectedEnv?.display_name || selected[0] : `${selected.length} 个环境`;
      const shown = envs.filter(e => `${e.env_id} ${e.display_name || ''}`.toLowerCase().includes(query.toLowerCase()));
      return h('span', { 'data-lan-env-scope': sessionId, className: 'lan-env-scope' },
        h('button', { ref: anchor, type: 'button', className: 'lan-env-scope-trigger', 'aria-label': '浏览器环境',
          'aria-description': selected.length ? label : '未选择环境',
          'aria-haspopup': 'dialog', 'aria-expanded': open,
          title: selected.length ? `${label} · ${selected.join('、')}` : '选择本会话的浏览器环境',
          onClick: () => setOpen(x => !x) },
          h(LanGlyph, { size: 16 }), h('span', { className: 'lan-env-scope-label' }, label),
          h('svg', { className: 'lan-env-scope-chevron', width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': true },
            h('path', { d: 'm3.5 5 2.5 2.5L8.5 5', fill: 'none', stroke: 'currentColor',
              strokeWidth: 1.3, strokeLinecap: 'round', strokeLinejoin: 'round' }))),
        open && h('div', { ref: menu, popover: 'manual', role: 'dialog', 'aria-label': '选择本会话的浏览器环境',
          'data-lan-env-menu': sessionId, className: 'lan-env-scope-menu' },
          h('div', { style: { fontWeight: 600, marginBottom: 6 } }, '浏览器环境（可多选）'),
          h('div', { style: { fontSize: 12, opacity: .65, lineHeight: 1.6, marginBottom: 10 } },
            '仅在需要操作浏览器时使用所选环境。选择不会立即切换浏览器。'),
          h('input', { type: 'search', placeholder: '搜索环境名称或编号', 'aria-label': '搜索浏览器环境',
            value: query, onChange: e => setQuery(e.target.value),
            style: { boxSizing: 'border-box', width: '100%', padding: '7px 9px', marginBottom: 8,
              border: '1px solid var(--dsw-alias-border-l2, #ddd)', borderRadius: 6,
              background: 'transparent', color: 'inherit', font: 'inherit' } }),
          error && h('div', { role: 'alert', style: { color: '#c45532', padding: '6px 0' } }, error),
          !data ? h('div', null, error ? '环境不可用，请重试' : '正在读取环境…') :
            h('div', { role: 'group', 'aria-label': '允许操作的环境', style: { maxHeight: 230, overflowY: 'auto' } },
              ...shown.map(env => h('label', { key: env.env_id, className: 'lan-env-scope-option' },
                h('input', { type: 'checkbox', checked: selected.includes(env.env_id), disabled: busy,
                  'data-env-id': env.env_id, onChange: event => save(event.target.checked ?
                    [...selected, env.env_id] : selected.filter(id => id !== env.env_id)) }),
                h('span', null, env.env_id),
                env.display_name && env.display_name !== env.env_id &&
                  h('span', { style: { opacity: .65, overflow: 'hidden', textOverflow: 'ellipsis' } }, env.display_name))),
              shown.length === 0 && h('div', { style: { padding: 8, opacity: .65 } }, '没有匹配的环境')),
          h('div', { style: { display: 'flex', alignItems: 'center', gap: 8, borderTop: '1px solid var(--dsw-alias-border-l2, #ddd)', paddingTop: 8, marginTop: 8 } },
            h('span', { role: 'status', style: { flex: 1, fontSize: 12, opacity: .65 } }, busy ? '保存中…' : `已选 ${selected.length} 个`),
            h('button', { type: 'button', className: 'lan-env-scope-menu-button', disabled: busy || !selected.length, onClick: () => save([]) }, '清空'),
            h('button', { type: 'button', className: 'lan-env-scope-menu-button', onClick: () => { setOpen(false); anchor.current?.focus(); } }, '完成'))));
    }

    function installEnvScopePicker(ctx) {
      ctx.effect(() => {
        const channel = new BroadcastChannel('lan-session-browser-scope');
        // Broadcast only local saves, not received notifications.
        const local = event => { if (!event.fromChannel) channel.postMessage(event.detail); };
        // CustomEvent does not preserve arbitrary initializer properties.
        channel.onmessage = event => {
          const notification = new CustomEvent('changed', { detail: event.data });
          notification.fromChannel = true;
          scopeEvents.dispatchEvent(notification);
        };
        scopeEvents.addEventListener('changed', local);
        return () => { scopeEvents.removeEventListener('changed', local); channel.close(); };
      }, 'lan-seats: sync browser selections across workbench windows');
      const name = 'conversation.hero.options';
      ctx.slots.inject(name, () => ctx.slots.register({ name, id: 'lan-browser-environments', order: -100 },
        props => h(EnvScopePicker, { ...props, key: props.sessionId })));
    }

    let conversationLayoutWrite = Promise.resolve();

    function ConversationDockToggle({ sessionId }) {
      const modeKey = 'lan-conversation-dock-mode-v1';
      const widthKey = 'lan-conversation-width-v1';
      const previewWidthKey = 'lan-file-preview-width-v1';
      const defaultWidth = () => Math.min(420, Math.max(260, Math.round(innerWidth * .34)));
      const [mode, setMode] = React.useState(() => {
        try {
          const saved = localStorage.getItem(modeKey);
          if (saved === 'left' || saved === 'right') return saved;
          return saved === 'fixed' && localStorage.getItem('lan-conversation-dock-v1') === 'right' ? 'right' : 'left';
        } catch { return 'left'; }
      });
      const width = React.useRef(null);
      const toolbar = React.useRef(null);
      const updateWidth = React.useRef(null);
      const edited = React.useRef(false);
      const previewWidth = React.useRef(420);
      if (width.current === null) {
        try {
          const savedPreview = Number(localStorage.getItem(previewWidthKey));
          if (Number.isInteger(savedPreview) && savedPreview >= 200 && savedPreview <= 720) previewWidth.current = savedPreview;
          const saved = Number(localStorage.getItem(widthKey));
          if (saved >= 240 && saved <= 720) width.current = Math.round(saved);
        } catch {}
        width.current ??= defaultWidth();
      }
      const persist = (nextMode, nextWidth) => {
        edited.current = true;
        try {
          localStorage.setItem(modeKey, nextMode);
          localStorage.setItem(widthKey, String(nextWidth));
        } catch {}
        conversationLayoutWrite = conversationLayoutWrite
          .then(() => call('/v1/lan/conversation-layout', { mode: nextMode, width: nextWidth }))
          .catch(() => {});
      };
      React.useEffect(() => {
        let active = true;
        conversationLayoutWrite.then(() => call('/v1/lan/conversation-layout', {})).then(reply => {
          const layout = reply?.layout;
          if (!active || edited.current || !layout ||
              !['left', 'right'].includes(layout.mode) ||
              !Number.isInteger(layout.width) || layout.width < 240 || layout.width > 720) return;
          width.current = layout.width;
          if (mode === layout.mode) updateWidth.current?.(layout.width);
          setMode(layout.mode);
        }).catch(() => {});
        return () => { active = false; };
      }, []);
      React.useLayoutEffect(() => {
        const root = document.documentElement;
        const column = toolbar.current?.closest('.mP3x-q_centerCol');
        const sidebar = document.querySelector('.mP3x-q_sidebarCol');
        const frameElement = column?.closest('.mP3x-q_frame');
        if (!frameElement || !sidebar) return;
        let sidebarWidth = Math.round(sidebar.getBoundingClientRect().width);
        const notify = (action, value = width.current) => console.info('LAN_OVERLAY_UI:' + JSON.stringify({
          action, sidebar_width: sidebarWidth, conversation_width: value,
          fixed_right: mode === 'right', docked_left: mode === 'left', session_id: sessionId || '',
        }));
        const handle = document.createElement('div');
        handle.className = 'lan-conversation-resize';
        handle.tabIndex = 0;
        handle.setAttribute('role', 'separator');
        handle.setAttribute('aria-orientation', 'vertical');
        handle.setAttribute('aria-label', '调整会话栏宽度');
        handle.title = '拖动调整会话栏宽度，双击恢复默认';
        column.append(handle);

        const maxWidth = () => Math.max(0, Math.min(720, innerWidth - sidebarWidth - 200));
        const clamp = value => Math.min(Math.max(240, maxWidth()), Math.max(240, Math.round(value)));
        let requested = width.current;
        const reflect = value => {
          requested = value;
          frameElement.style.setProperty('--lan-conversation-preferred', value + 'px');
          const max = maxWidth();
          handle.setAttribute('aria-valuemin', Math.min(240, max));
          handle.setAttribute('aria-valuemax', max);
          handle.setAttribute('aria-valuenow', Math.min(value, max));
        };
        const save = value => {
          width.current = value;
          persist(mode, value);
        };
        const update = value => {
          if (value === requested) return;
          reflect(value);
          notify('dock-resize', value);
        };
        const previousMode = root.dataset.lanConversationDockMode;
        const previousWidth = frameElement.style.getPropertyValue('--lan-conversation-preferred');
        root.dataset.lanConversationDocked = 'true';
        root.dataset.lanConversationDockMode = mode;
        reflect(requested);
        if (previousMode !== mode) notify('dock');
        else if (previousWidth !== requested + 'px') notify('dock-resize');
        updateWidth.current = update;

        let gesture = null;
        let frame = 0;
        const dragWidth = x => clamp(gesture.width + (x - gesture.start) * (mode === 'left' ? 1 : -1));
        const finish = (event, commit = false) => {
          if (!gesture || (event?.pointerId != null && event.pointerId !== gesture.id)) return;
          if (frame) cancelAnimationFrame(frame);
          frame = 0;
          if (commit && gesture.moved) save(dragWidth(event.clientX));
          const pointer = gesture.id;
          gesture = null;
          if (handle.hasPointerCapture(pointer)) handle.releasePointerCapture(pointer);
          delete handle.dataset.dragging;
          reflect(width.current);
          notify('dock-resize-end');
        };
        handle.onpointerdown = event => {
          if (event.button !== 0 || gesture || maxWidth() <= 240) return;
          handle.setPointerCapture(event.pointerId);
          handle.focus({ preventScroll: true });
          edited.current = true;
          gesture = { id: event.pointerId, start: event.clientX, width: Math.min(requested, maxWidth()), moved: false };
          handle.dataset.dragging = 'true';
          notify('dock-resize-start');
        };
        handle.onpointermove = event => {
          if (gesture?.id !== event.pointerId) return;
          if (event.clientX !== gesture.start) gesture.moved = true;
          gesture.next = dragWidth(event.clientX);
          if (!frame) frame = requestAnimationFrame(() => { frame = 0; update(gesture.next); });
        };
        handle.onpointerup = event => finish(event, true);
        handle.onpointercancel = handle.onlostpointercapture = event => finish(event);
        const commitWidth = value => { update(value); save(value); };
        handle.ondblclick = () => commitWidth(defaultWidth());
        handle.onkeydown = event => {
          if (event.key === 'Escape' && gesture) {
            finish();
          } else if (event.key === 'Home') {
            commitWidth(defaultWidth());
          } else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
            const delta = (event.key === 'ArrowRight' ? 16 : -16) * (mode === 'left' ? 1 : -1);
            if (maxWidth() <= 240) return;
            commitWidth(clamp(Math.min(requested, maxWidth()) + delta));
          } else {
            return;
          }
          event.preventDefault();
        };
        const rightbar = frameElement.querySelector('[data-rightbar-col]');
        const previewDividers = [];
        const reflectPreview = value => {
          frameElement.style.setProperty('--lan-file-preview-preferred', value + 'px');
        };
        reflectPreview(previewWidth.current);
        const updatePreviewDividers = () => {
          if (!rightbar) return;
          const chat = column.getBoundingClientRect();
          const preview = rightbar.getBoundingClientRect();
          const linked = preview.width > 0 && Math.abs(chat.right - preview.left) < 1;
          frameElement.toggleAttribute('data-lan-preview-linked', linked);
          for (const { divider, shared } of previewDividers) {
            const value = Math.round(shared ? chat.width : preview.width);
            divider.setAttribute('aria-valuenow', value);
          }
        };
        const addPreviewDivider = shared => {
          const divider = document.createElement('div');
          divider.className = 'lan-file-preview-resize' + (shared ? ' lan-file-preview-resize-shared' : '');
          divider.tabIndex = 0;
          divider.setAttribute('role', 'separator');
          divider.setAttribute('aria-orientation', 'vertical');
          divider.title = shared ? '调整会话与预览的分割线' : '调整文件预览宽度';
          divider.setAttribute('aria-label', divider.title);
          frameElement.append(divider);
          let drag = null;
          let dragFrame = 0;
          const limits = () => {
            const chat = Math.round(column.getBoundingClientRect().width);
            const preview = Math.round(rightbar.getBoundingClientRect().width);
            if (!preview || (shared && !frameElement.hasAttribute('data-lan-preview-linked'))) return null;
            const total = chat + preview;
            const max = shared ? Math.min(maxWidth(), total - 200) : Math.min(720, innerWidth - sidebarWidth - chat);
            const min = shared ? Math.max(240, total - 720) : 200;
            return { chat, preview, min: Math.min(min, max), max };
          };
          const widthsAt = (size, delta) => {
            const target = (shared ? size.chat : size.preview) + delta * (shared ? 1 : -1);
            const next = Math.min(size.max, Math.max(size.min, Math.round(target)));
            return shared ? { chat: next, preview: size.chat + size.preview - next }
                          : { chat: size.chat, preview: next };
          };
          const apply = sizes => {
            if (shared) reflect(sizes.chat);
            reflectPreview(sizes.preview);
          };
          const commit = (size, sizes) => {
            if (sizes.preview === size.preview) return;
            if (shared) save(sizes.chat);
            previewWidth.current = sizes.preview;
            try { localStorage.setItem(previewWidthKey, String(sizes.preview)); } catch {}
          };
          const finishPreview = (event, accept = false) => {
            if (!drag || (event?.pointerId != null && event.pointerId !== drag.pointer)) return;
            if (dragFrame) cancelAnimationFrame(dragFrame);
            dragFrame = 0;
            if (accept) commit(drag, widthsAt(drag, event.clientX - drag.x));
            const pointer = drag.pointer;
            drag = null;
            if (divider.hasPointerCapture(pointer)) divider.releasePointerCapture(pointer);
            delete divider.dataset.dragging;
            if (shared) reflect(width.current);
            reflectPreview(previewWidth.current);
            notify('dock-resize-end');
          };
          divider.onpointerdown = event => {
            if (event.button !== 0 || drag) return;
            const size = limits();
            if (!size || size.max <= size.min) return;
            drag = { ...size, x: event.clientX, pointer: event.pointerId };
            if (shared) edited.current = true;
            divider.setPointerCapture(event.pointerId);
            divider.focus({ preventScroll: true });
            divider.dataset.dragging = 'true';
            notify('dock-resize-start');
          };
          divider.onpointermove = event => {
            if (drag?.pointer !== event.pointerId) return;
            drag.next = widthsAt(drag, event.clientX - drag.x);
            if (!dragFrame) dragFrame = requestAnimationFrame(() => { dragFrame = 0; apply(drag.next); });
          };
          divider.onpointerup = event => finishPreview(event, true);
          divider.onpointercancel = divider.onlostpointercapture = event => finishPreview(event);
          divider.onkeydown = event => {
            if (event.key === 'Escape' && drag) {
              finishPreview();
            } else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
              const size = limits();
              if (!size || size.max <= size.min) return;
              const next = widthsAt(size, event.key === 'ArrowRight' ? 16 : -16);
              apply(next);
              commit(size, next);
              if (shared) notify('dock-resize');
            } else {
              return;
            }
            event.preventDefault();
          };
          addEventListener('blur', finishPreview);
          previewDividers.push({ divider, shared, remove: () => {
            finishPreview();
            removeEventListener('blur', finishPreview);
            divider.remove();
          } });
        };
        if (rightbar) {
          addPreviewDivider(false);
          addPreviewDivider(true);
        }
        const resizeHandle = () => {
          sidebarWidth = Math.round(sidebar.getBoundingClientRect().width);
          root.style.setProperty('--lan-sidebar-width', sidebarWidth + 'px');
          reflect(requested);
        };
        resizeHandle();
        const resize = new ResizeObserver(resizeHandle);
        resize.observe(sidebar);
        const previewResize = rightbar ? new ResizeObserver(updatePreviewDividers) : null;
        previewResize?.observe(rightbar);
        previewResize?.observe(column);
        addEventListener('resize', resizeHandle);
        addEventListener('blur', finish);
        return () => {
          finish();
          resize.disconnect();
          previewResize?.disconnect();
          previewDividers.forEach(({ remove }) => remove());
          frameElement.removeAttribute('data-lan-preview-linked');
          removeEventListener('resize', resizeHandle);
          removeEventListener('blur', finish);
          updateWidth.current = null;
          handle.remove();
        };
      }, [mode, sessionId]);
      return h('span', { ref: toolbar, className: 'lan-conversation-layout', role: 'group', 'aria-label': '会话栏位置' },
        ...[['left', '左侧贴靠', 'M9 4v16'], ['right', '右侧固定插入', 'M15 4v16']].map(([value, label, divider]) =>
          h('button', {
            key: value, type: 'button', 'aria-label': label, title: label, 'aria-pressed': mode === value,
            onClick: () => {
              if (value === mode) return;
              persist(value, width.current);
              setMode(value);
            },
          }, h('svg', { viewBox: '0 0 24 24', fill: 'none', 'aria-hidden': true },
            h('rect', { x: 3, y: 4, width: 18, height: 16, rx: 2 }), h('path', { d: divider })))),
      );
    }

    function AgentPageActivity({ sessionId }) {
      const [pages, setPages] = React.useState([]);
      const [open, setOpen] = React.useState(false);
      const trigger = React.useRef(null);
      const popup = React.useRef(null);
      React.useEffect(() => {
        if (!open || !pages.length || !trigger.current || !popup.current) return;
        const menu = popup.current;
        const anchor = trigger.current.getBoundingClientRect();
        menu.style.left = Math.max(8, Math.min(anchor.right - 210, innerWidth - 218)) + 'px';
        menu.style.top = anchor.bottom + 4 + 'px';
        menu.showPopover();
        const close = () => setOpen(false);
        const toggle = event => { if (event.newState === 'closed') close(); };
        menu.addEventListener('toggle', toggle);
        addEventListener('resize', close);
        return () => {
          menu.removeEventListener('toggle', toggle);
          removeEventListener('resize', close);
          menu.hidePopover();
        };
      }, [open, pages.length > 0]);
      React.useEffect(() => {
        if (!sessionId) return;
        let active = true;
        let timer;
        const refresh = async () => {
          try {
            const result = await call('/v1/session/page-activity', { session_id: sessionId });
            if (active && result?.ok && Array.isArray(result.pages)) setPages(result.pages);
          } catch {}
          if (active) timer = setTimeout(refresh, 950);
        };
        refresh();
        return () => { active = false; clearTimeout(timer); };
      }, [sessionId]);
      if (!pages.length) return null;
      const stop = async tabId => {
        try {
          const result = await call('/v1/session/page-activity', { session_id: sessionId, stop_tab_id: tabId });
          if (result?.ok && Array.isArray(result.pages)) setPages(result.pages);
        } catch {}
      };
      return h('span', { className: 'lan-agent-pages' },
        h('button', { ref: trigger, type: 'button', className: 'lan-env-scope-menu-button',
          title: 'Agent 标签页', 'aria-label': 'Agent 标签页', 'aria-expanded': open,
          'aria-haspopup': 'dialog',
          onClick: () => setOpen(value => !value) }, pages.length + ' 个运行中'),
        open && h('span', { ref: popup, popover: 'auto', className: 'lan-agent-pages-list',
          role: 'dialog', 'aria-label': '运行中的标签页' },
          ...pages.map(page => h('span', { className: 'lan-agent-page', key: page.tab_id },
            h('span', { title: page.title || page.env },
              (page.title || page.env) + (page.state === 'waiting' ? ' · 等待中' : '')),
            h('button', { type: 'button', className: 'lan-env-scope-menu-button',
              disabled: page.state === 'stopping', onClick: () => stop(page.tab_id) },
              page.state === 'stopping' ? '正在停止' : '停止')))));
    }

    function watchConversationDockRegions() {
      const root = document.documentElement;
      const selector = '.mP3x-q_frame,.mP3x-q_centerCol,[data-rightbar-col],[data-sidebar-right-panel]';
      let scheduled = 0;
      let last = '';
      let observed = [];
      const resize = new ResizeObserver(schedule);
      const publish = state => {
        const next = JSON.stringify({ action: 'dock-regions', ...state });
        if (next === last) return;
        last = next;
        console.info('LAN_OVERLAY_UI:' + next);
      };
      const bounds = element => {
        if (!element || element.closest('[hidden], [inert]') ||
            getComputedStyle(element).visibility !== 'visible') return null;
        const rect = element.getBoundingClientRect();
        const x = Math.max(0, Math.round(rect.left)), y = Math.max(0, Math.round(rect.top));
        const right = Math.min(innerWidth, Math.round(rect.right));
        const bottom = Math.min(innerHeight, Math.round(rect.bottom));
        return right > x && bottom > y ? [x, y, right, bottom] : null;
      };
      function schedule() {
        if (scheduled) return;
        scheduled = requestAnimationFrame(() => {
          scheduled = 0;
          const frame = document.querySelector('.mP3x-q_frame');
          const conversation = frame?.querySelector('.mP3x-q_centerCol');
          const rightbar = frame?.querySelector('[data-rightbar-col]');
          const preview = rightbar?.querySelector('[data-sidebar-right-open]:not([hidden] *)');
          const next = [frame, conversation, rightbar];
          if (next.some((node, i) => node !== observed[i])) {
            resize.disconnect();
            next.forEach(node => { if (node) resize.observe(node); });
            observed = next;
          }
          if (root.dataset.lanConversationDocked !== 'true' || !conversation) {
            publish({});
            return;
          }
          publish({ viewport_width: innerWidth, viewport_height: innerHeight,
            conversation: bounds(conversation), preview: bounds(preview) });
        });
      }
      const mutations = new MutationObserver(records => {
        if (records.some(record => record.type === 'attributes'
          ? record.target.matches(selector + ',html,[data-sidebar-right-session]')
          : [...record.addedNodes, ...record.removedNodes].some(node =>
            node.nodeType === 1 && (node.matches(selector) || node.querySelector(selector))))) schedule();
      });
      mutations.observe(root, { subtree: true, childList: true, attributes: true,
        attributeFilter: ['hidden', 'inert', 'data-sidebar-right-open',
          'data-lan-conversation-docked', 'data-lan-conversation-dock-mode'] });
      addEventListener('resize', schedule);
      schedule();
      return () => {
        mutations.disconnect();
        resize.disconnect();
        removeEventListener('resize', schedule);
        if (scheduled) cancelAnimationFrame(scheduled);
        publish({});
      };
    }

    function installConversationDockToggle(ctx) {
      ctx.effect(() => {
        const style = document.createElement('style');
        style.id = 'lan-conversation-dock-style';
        style.textContent = `
          .lan-env-scope{display:inline-flex;min-width:0;max-width:100%}
          .lan-conversation-toolbar{display:inline-flex;align-items:center;min-width:0;max-width:100%;gap:2px;padding-inline:2px;border-radius:var(--dsw-radius-sm,8px);box-shadow:inset 0 0 0 1px var(--dsw-alias-border-l1,#0000000a)}
          .lan-conversation-toolbar>.lan-env-scope{flex:1 1 auto}
          .lan-conversation-layout{position:relative;display:inline-flex;align-items:center;flex:none;gap:2px;padding-inline-start:3px}
          .lan-conversation-layout::before{content:'';position:absolute;inset-block:6px;inset-inline-start:0;border-inline-start:1px solid var(--dsw-alias-border-l2,#dce1e8)}
          :is(.lan-env-scope-trigger,.lan-conversation-layout button,.lan-env-scope-menu-button){
            box-sizing:border-box;display:inline-flex;align-items:center;justify-content:center;height:28px;margin:0;border:0;
            border-radius:var(--dsw-radius-sm,8px);background:transparent;color:var(--dsw-alias-label-secondary,#61666b);cursor:pointer;
            transition:background-color 120ms ease-out,color 120ms ease-out;
          }
          .lan-env-scope-trigger{gap:5px;min-width:0;max-width:min(144px,100%);padding:0 6px;font:inherit;font-size:12px;white-space:nowrap}
          .lan-env-scope-trigger svg{flex:none}
          .lan-env-scope-label{min-width:0;overflow:hidden;text-overflow:ellipsis}
          .lan-conversation-layout button{flex:none;width:28px;padding:0}
          .lan-conversation-layout button svg{display:block;width:16px;height:16px;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
          :is(.lan-env-scope-trigger,.lan-conversation-layout button,.lan-env-scope-menu-button):hover:not(:disabled){background:var(--dsw-alias-interactive-bg-hover,#2631480f);color:var(--dsw-alias-label-primary,#0f1115)}
          :is(.lan-env-scope-trigger[aria-expanded=true],.lan-conversation-layout button[aria-pressed=true]){background:var(--dsw-alias-button-ghost-active-fill,#ebeef2);color:var(--dsw-alias-label-primary,#0f1115)}
          :is(.lan-env-scope-trigger,.lan-conversation-layout button,.lan-env-scope-menu-button):active:not(:disabled){background:var(--dsw-alias-interactive-bg-active,#2631481a)}
          :is(.lan-env-scope-trigger,.lan-conversation-layout button,.lan-env-scope-menu-button):focus-visible{outline:2px solid var(--dsw-alias-button-info-fill,#4176e6);outline-offset:-2px}
          .lan-env-scope-chevron{transition:rotate 150ms ease-out}
          .lan-env-scope-trigger[aria-expanded=true] .lan-env-scope-chevron{rotate:180deg}
          .lan-env-scope-menu{
            position:fixed;inset:auto;margin:0;box-sizing:border-box;padding:12px;overflow:auto;font-size:13px;
            border:1px solid var(--dsw-alias-border-l2,#ddd);border-radius:var(--dsw-radius-md,12px);
            background:var(--dsw-alias-bg-layer-2,#fff);color:var(--dsw-alias-label-primary,#0f1115);
            box-shadow:0 8px 24px color-mix(in srgb,var(--dsw-alias-bg-mask-1,#0000003d) 65%,transparent);
          }
          .lan-env-scope-menu:popover-open{animation:lan-env-scope-enter 150ms cubic-bezier(.2,.7,.3,1) both}
          .lan-env-scope-menu[data-lan-placement=above]{--lan-menu-enter-y:4px}
          @keyframes lan-env-scope-enter{from{opacity:0;translate:0 var(--lan-menu-enter-y,-4px)}to{opacity:1;translate:0 0}}
          .lan-env-scope-option{display:flex;align-items:center;gap:9px;padding:8px 4px;border-radius:var(--dsw-radius-sm,8px);cursor:pointer}
          .lan-env-scope-option:hover,.lan-env-scope-option:focus-within{background:var(--dsw-alias-interactive-bg-hover,#2631480f)}
          .lan-env-scope-option:has(input:disabled){cursor:wait}
          .lan-env-scope-menu-button{padding-inline:8px;font:inherit;font-size:12px;white-space:nowrap}
          .lan-env-scope-menu-button:disabled{opacity:.5;cursor:default}
          .lan-agent-pages{position:relative;display:inline-flex;white-space:nowrap}
          .lan-agent-pages-list{position:fixed;inset:auto;margin:0;box-sizing:border-box;width:min(210px,calc(100vw - 16px));padding:6px;background:var(--dsw-alias-bg-layer-2,#fff);color:var(--dsw-alias-label-primary,#0f1115);border:1px solid var(--dsw-alias-border-l2,#ddd);border-radius:8px}
          .lan-agent-page{display:flex;align-items:center;justify-content:space-between;gap:4px;font-size:12px}
          .lan-agent-page>span{overflow:hidden;text-overflow:ellipsis}
          @media(prefers-reduced-motion:reduce){
            :is(.lan-env-scope-trigger,.lan-conversation-layout button,.lan-env-scope-menu-button,.lan-env-scope-chevron){transition:none}
            .lan-env-scope-menu:popover-open{animation:none}
          }
          html[data-lan-conversation-docked=true] .lan-env-scope-trigger{gap:3px;padding-inline:4px;max-width:clamp(44px,calc(var(--lan-conversation-width) - 220px),144px)}
          html[data-lan-conversation-docked=true],html[data-lan-conversation-docked=true] body{background:transparent!important;overflow:hidden!important}
          html[data-lan-conversation-docked=true] .mP3x-q_frame{
            --lan-conversation-width:min(var(--lan-conversation-preferred,360px),max(0px,calc(100vw - var(--lan-sidebar-width,280px) - 200px)));
            --lan-preview-width:0px;
            background:transparent!important
          }
          html[data-lan-conversation-docked=true] .mP3x-q_frame:has(>[data-rightbar-col] [data-sidebar-right-open]:not([hidden] *)){
            --lan-preview-width:min(var(--lan-file-preview-preferred,420px),max(0px,calc(100vw - var(--lan-sidebar-width,280px) - var(--lan-conversation-width))));
          }
          html[data-lan-conversation-docked=true] .GAkraW_root{position:relative!important;display:block!important;width:100%!important;height:100%!important;min-width:100%!important;overflow:hidden!important;background:transparent!important}
          html[data-lan-conversation-docked=true] .mP3x-q_sidebarCol{background:var(--dsw-alias-bg-base,#fff)!important;z-index:3!important}
          html[data-lan-conversation-docked=true] .mP3x-q_centerCol{
            position:absolute!important;grid-area:auto!important;inset:0 var(--lan-preview-width) 0 auto!important;width:var(--lan-conversation-width)!important;
            min-width:0!important;max-width:var(--lan-conversation-width)!important;box-sizing:border-box!important;
            overflow:hidden!important;background:var(--dsw-alias-bg-base,#fff)!important;border-radius:0!important;z-index:3!important
          }
          html[data-lan-conversation-dock-mode=left] .mP3x-q_centerCol{inset:0 auto 0 var(--lan-sidebar-width,280px)!important;box-shadow:8px 0 24px -10px #0f172a42!important}
          /* Keep the native DSH file viewer mounted even when DSH uses its fullscreen layout. */
          html[data-lan-conversation-docked=true] .mP3x-q_frame>[data-rightbar-col]{
            position:absolute!important;grid-area:auto!important;inset:0 0 0 auto!important;
            width:var(--lan-preview-width)!important;min-width:0!important
          }
          html[data-lan-conversation-docked=true] [data-rightbar-col] [data-sidebar-right-open]{
            width:100%!important;max-width:100%!important;--dsh-sidebar-width:var(--lan-preview-width)!important;
            background:var(--dsw-alias-bg-base,#fff);box-shadow:-8px 0 24px -10px #0f172a42
          }
          html[data-lan-conversation-docked=true] [data-rightbar-col] [data-sidebar-right-panel]
            :is([data-dockkit-host=dock],[data-dockkit-empty],[data-dockkit-divider]){transition:none!important}
          html[data-lan-conversation-docked=true] .mP3x-q_frame>[data-side=rightbar]{display:none!important}
          .lan-file-preview-resize{
            display:none;position:absolute;z-index:45;inset-block:0;right:calc(var(--lan-preview-width) - 8px);
            width:8px;cursor:col-resize;touch-action:none;user-select:none
          }
          html[data-lan-conversation-docked=true] .mP3x-q_frame:has(>[data-rightbar-col] [data-sidebar-right-open]:not([hidden] *))
            >.lan-file-preview-resize:not(.lan-file-preview-resize-shared){display:block}
          html[data-lan-conversation-docked=true] .mP3x-q_frame[data-lan-preview-linked]:has(>[data-rightbar-col] [data-sidebar-right-open]:not([hidden] *))
            >.lan-file-preview-resize-shared{display:block;top:28px}
          .mP3x-q_frame[data-lan-preview-linked]>.lan-file-preview-resize:not(.lan-file-preview-resize-shared){bottom:auto;height:28px}
          .mP3x-q_frame[data-lan-preview-linked]>.lan-file-preview-resize:not(.lan-file-preview-resize-shared)::before{
            content:'';position:absolute;top:12px;left:4px;width:2px;height:2px;border-radius:50%;
            color:var(--dsw-alias-label-tertiary,#7c828b);background:currentColor;box-shadow:0 -4px currentColor,0 4px currentColor
          }
          html[data-lan-conversation-dock-mode=left] .mP3x-q_frame[data-lan-preview-linked] .lan-conversation-resize{display:none}
          .lan-file-preview-resize::after{content:'';position:absolute;inset-block:0;left:0;width:1px;background:var(--dsw-alias-border-l2,#0000001a)}
          .lan-file-preview-resize:is(:hover,:focus-visible,[data-dragging=true])::after{width:2px;background:var(--dsw-alias-button-info-fill,#4176e6)}
          .lan-conversation-resize{position:absolute;z-index:10;inset-block:0;left:0;width:8px;cursor:col-resize;touch-action:none;user-select:none}
          html[data-lan-conversation-dock-mode=left] .lan-conversation-resize{left:auto;right:0}
          .lan-conversation-resize::after{content:'';position:absolute;inset-block:0;left:0;width:1px;background:var(--dsw-alias-border-l2,#0000001a)}
          html[data-lan-conversation-dock-mode=left] .lan-conversation-resize::after{left:auto;right:0}
          .lan-conversation-resize:is(:hover,:focus-visible,[data-dragging=true])::after{width:2px;background:var(--dsw-alias-button-info-fill,#4176e6)}
        `;
        (document.head || document.documentElement).append(style);
        const stopWatching = watchConversationDockRegions();
        return () => {
          stopWatching();
          style.remove();
          delete document.documentElement.dataset.lanConversationDocked;
          delete document.documentElement.dataset.lanConversationDockMode;
        };
      }, 'lan-seats: right conversation dock');
      ctx.slots.inject('conversation.session.header.actions', () => ctx.slots.register(
        { name: 'conversation.session.header.actions', id: 'lan-conversation-dock-toggle', order: 90 },
        props => h('span', { className: 'lan-conversation-toolbar', role: 'group',
          'aria-label': '浏览器环境与会话布局', key: props.sessionId || 'lan-dock' },
          h(EnvScopePicker, props), h(ConversationDockToggle, props), h(AgentPageActivity, props))
      ));
    }

    function installSidebarEnvSwitcher(ctx) {
      ctx.effect(() => {
        const style = document.createElement('style');
        style.id = 'lan-env-sidebar-style';
        style.textContent = `
          .lan-env-sidebar-toggle{margin:0 5px;flex:none;display:grid;place-items:center;width:24px;height:24px;border:1px solid transparent;border-radius:6px;background:transparent;color:var(--dsw-alias-text-secondary,#687386);padding:0;cursor:pointer}
          .lan-env-sidebar-toggle:hover{border-color:var(--dsw-alias-border-l2,#d9dde5)}
          .lan-env-sidebar-toggle svg{display:block;width:16px;height:16px}
          [data-lan-env-mode=true] [data-lan-env-header]{justify-content:flex-start}
          [data-lan-env-mode=true] [data-lan-env-header] :is([class*=_searchSlot],[class*=_headerActions]){display:none}
          .lan-env-sidebar-create{margin-left:auto;margin-right:4px;display:none;align-items:center}
          [data-lan-env-mode=true] .lan-env-sidebar-create{display:flex}
          .lan-env-sidebar-view{display:flex;flex-direction:column;gap:3px;min-height:0;overflow:auto;padding:2px 8px 12px}
          .lan-env-sidebar-view[hidden]{display:none}
          .lan-env-sidebar-empty{padding:12px 8px;color:var(--dsw-alias-text-secondary,#687386);font-size:12px}
          .lan-env-sidebar-item-header{display:flex;align-items:center;min-width:0}
          .lan-env-sidebar-item-header .lan-env-sidebar-env{flex:1;min-width:0}
          .lan-env-sidebar-handle{flex:none;width:22px;height:26px;display:grid;place-items:center;border-radius:4px;color:var(--dsw-alias-text-secondary,#687386);cursor:grab;user-select:none}
          .lan-env-sidebar-handle:hover{background:rgba(90,120,170,.12);color:var(--dsw-alias-text-accent,#2367df)}
          .lan-env-sidebar-item{position:relative;border-radius:6px;transition:opacity 120ms ease}
          .lan-env-sidebar-item[data-dragging=true]{opacity:.46}
          .lan-env-sidebar-item[data-drop]::after{content:'';position:absolute;inset-inline:4px;height:2px;border-radius:2px;background:var(--dsw-alias-text-accent,#2367df);pointer-events:none}
          .lan-env-sidebar-item[data-drop=before]::after{top:0}
          .lan-env-sidebar-item[data-drop=after]::after{bottom:0}
          @media(prefers-reduced-motion:reduce){.lan-env-sidebar-item{transition:none}}
          .lan-env-sidebar-env{display:block;width:100%;border:0;border-radius:6px;background:transparent;color:inherit;text-align:left;font:inherit;padding:7px 8px;cursor:pointer}
          .lan-env-sidebar-env:hover,.lan-env-sidebar-account:hover{background:rgba(90,120,170,.08)}
          .lan-env-sidebar-env[data-selected=true]{color:var(--dsw-alias-text-accent,#2367df);background:rgba(35,103,223,.07)}
          .lan-env-sidebar-name{display:grid;grid-template-columns:18px minmax(0,1fr) 28px 7px;align-items:center;gap:6px;min-width:0;font-size:13px;font-weight:600}
          .lan-env-sidebar-name>span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
          .lan-env-sidebar-meta{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:2px 0 0 20px;color:var(--dsw-alias-text-secondary,#687386);font-size:11px}
          .lan-env-sidebar-accounts{display:grid;margin:0 0 3px 18px;padding-left:9px;border-left:1px solid var(--dsw-alias-border-l2,#d9dde5)}
          .lan-env-sidebar-account{display:grid;grid-template-columns:18px minmax(0,1fr) 28px 7px;align-items:center;gap:6px;min-width:0;width:100%;border:0;border-radius:5px;background:transparent;color:inherit;text-align:left;font:inherit;font-size:12px;padding:6px 8px;cursor:pointer}
          .lan-env-sidebar-account span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
          .lan-env-sidebar-dot{display:inline-block;width:9px;height:9px;flex:none;border-radius:50%;background:#7d8796;border:1px solid rgba(255,255,255,.92);box-shadow:0 0 0 1px rgba(71,82,99,.34),0 1px 4px rgba(30,41,59,.25);transition:background .18s ease,box-shadow .18s ease,transform .18s ease}
          .lan-env-sidebar-dot[data-state=unknown],.lan-env-sidebar-dot[data-state=stopped]{background:#8a94a3;box-shadow:0 0 0 1px rgba(71,82,99,.3),0 1px 3px rgba(30,41,59,.2)}
          .lan-env-sidebar-dot[data-state=running]{background:#16b364;box-shadow:0 0 0 1px rgba(4,120,87,.45),0 0 8px rgba(22,179,100,.72),0 1px 4px rgba(4,120,87,.35)}
          .lan-env-sidebar-dot[data-state=network-error]{background:#f59e0b;box-shadow:0 0 0 1px rgba(180,83,9,.52),0 0 9px rgba(245,158,11,.8),0 1px 4px rgba(180,83,9,.35);animation:lan-network-pulse 1.8s ease-in-out infinite}
          .lan-env-sidebar-dot[data-state=agent-running]{background:#2388ff;box-shadow:0 0 0 1px rgba(29,78,216,.58),0 0 10px rgba(35,136,255,.95),0 1px 5px rgba(29,78,216,.45);animation:lan-agent-pulse 1.15s ease-in-out infinite}
          .lan-env-sidebar-dot[data-state=agent-complete]{background:#4b72ff;box-shadow:0 0 0 1px rgba(49,46,129,.5),0 0 9px rgba(75,114,255,.88),0 1px 5px rgba(49,46,129,.38)}
          .lan-env-sidebar-dot[data-active=true]{transform:scale(1.08)}
          .lan-runtime-indicator[data-state=running]>span{color:#087443;font-weight:600}
          .lan-runtime-indicator[data-state=network-error]>span{color:#ad6100;font-weight:600}
          .lan-runtime-indicator[data-state=agent-running]>span,.lan-runtime-indicator[data-state=agent-complete]>span{color:#245dcc;font-weight:600}
          @keyframes lan-agent-pulse{0%,100%{opacity:1;box-shadow:0 0 0 1px rgba(29,78,216,.58),0 0 7px rgba(35,136,255,.72)}50%{opacity:.72;box-shadow:0 0 0 4px rgba(35,136,255,.14),0 0 15px rgba(35,136,255,.98)}}
          @keyframes lan-network-pulse{0%,100%{box-shadow:0 0 0 1px rgba(180,83,9,.52),0 0 6px rgba(245,158,11,.62)}50%{box-shadow:0 0 0 3px rgba(245,158,11,.14),0 0 12px rgba(245,158,11,.92)}}
          @media(prefers-reduced-motion:reduce){.lan-env-sidebar-dot{transition:none}.lan-env-sidebar-dot[data-state=agent-running],.lan-env-sidebar-dot[data-state=network-error]{animation:none}}
          .lan-current-badge{flex:none;width:28px;font-size:10px;font-weight:500;color:var(--dsw-alias-text-accent,#2367df);visibility:hidden}
          .lan-current-badge[data-current=true]{visibility:visible}
          .lan-env-sidebar-name>span:first-of-type,.lan-env-sidebar-account>span:first-of-type{flex:1;min-width:0}
          .lan-env-sidebar-meta[data-warning=true],.lan-runtime-indicator [data-warning=true]{color:#916000}
          .lan-runtime-indicator{display:inline-flex;align-items:center;gap:6px;min-width:0;overflow:hidden}
          .lan-runtime-indicator>span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
          .lan-env-sidebar-env:focus-visible,.lan-env-sidebar-account:focus-visible{outline:2px solid #276de1;outline-offset:-2px}
          .lan-env-sidebar-view[data-busy=true]{opacity:.82}
          .lan-env-sidebar-view [data-pending=true]{opacity:.68;cursor:progress}
        `;
        (document.head || document.documentElement).append(style);
        let mode = false, rows = [], active = '', confirmedActive = '', pendingAccount = '', observerQueued = 0, busy = false, queuedAction = null;
        let disposed=false, refreshing=null, refreshVersion=0, listSignature='', inFlightKey='', notice='';
        let runtime={states:{}},unsubscribeStatus=null,confirmedSession='';
        const syncStatus=()=>{if(mode&&!document.hidden&&!unsubscribeStatus)unsubscribeStatus=runtimeStatus.subscribe(data=>{runtime=data;if(!busy&&data.live_status==='ready'){active=confirmedActive=data.active||'';confirmedSession=data.active_session||'';if(active&&!rows.some(env=>env.env_id===active))refresh();}paintState();});else if((!mode||document.hidden)&&unsubscribeStatus){unsubscribeStatus();unsubscribeStatus=null;}};
        let savingOrder=false,dragSource=null,dropTarget=null;
        const clearDrop=()=>{if(dropTarget)delete dropTarget.dataset.drop;dropTarget=null;};
        const clearDrag=()=>{clearDrop();if(dragSource)delete dragSource.dataset.dragging;dragSource=null;};
        const controllers=new Set();
        let boundRoot=null,boundHeader=null,boundList=null,boundLabel=null,originalListDisplay='',originalLabel='',custom=null;
        const findPart=(root,part,selector='')=>[...root.querySelectorAll(selector+'[class*=_'+part+']')].find(node=>[...node.classList].some(name=>name.endsWith('_'+part)));
        const rowPositions=()=>{
          const positions=new Map();
          if(!custom?.isConnected||custom.hidden||matchMedia('(prefers-reduced-motion: reduce)').matches)return positions;
          const viewport=custom.getBoundingClientRect();
          for(const node of custom.querySelectorAll('.lan-env-sidebar-item')){
            const bounds=node.getBoundingClientRect();
            if(bounds.bottom>viewport.top&&bounds.top<viewport.bottom)positions.set(node.dataset.envId,bounds.top);
          }
          return positions;
        };
        const animateRows=positions=>{
          if(!positions.size)return;
          const moves=[];
          for(const node of custom.querySelectorAll('.lan-env-sidebar-item')){
            const top=positions.get(node.dataset.envId);
            if(top===undefined)continue;
            const distance=top-node.getBoundingClientRect().top;
            if(Math.abs(distance)>1)moves.push({node,distance});
          }
          for(const {node,distance} of moves)node.animate([{transform:`translateY(${distance}px)`},{transform:'translateY(0)'}],{duration:180,easing:'cubic-bezier(.22,.75,.28,1)'});
        };
        const request = async (path, body={}, timeout=12000) => {
          const controller=new AbortController();controllers.add(controller);
          const timer=setTimeout(()=>controller.abort(),timeout);
          try {
            const response = await fetch(`${BASE}${path}`, {method:'POST',headers:{'Content-Type':'application/json',Authorization:`Bearer ${TOKEN}`},body:JSON.stringify(body),signal:controller.signal});
            const data = await response.json();
            if (!response.ok || !data.ok) throw new Error(data.error || '操作失败');
            return data;
          } finally { clearTimeout(timer);controllers.delete(controller); }
        };
        const applyCatalog = data => {
          const envs=data.envs||[],layout=data.environment_layout||{};
          const groupPositions=new Map([...environmentGroups(envs,layout),''].map((name,index)=>[name,index]));
          const compare=manualEnvironmentCompare(layout);
          const nextRows=envs.slice().sort((a,b)=>groupPositions.get(a.group||'')-groupPositions.get(b.group||'')||compare(a,b)).map(env=>({env_id:env.env_id,group:env.group||'',revision:env.revision,display_name:env.display_name,account_count:env.account_count,selected_account_session:env.selected_account_session,
            accounts:(env.accounts||[]).map(a=>({account_id:a.account_id,session_env_id:a.session_env_id,platform_id:a.platform_id,platform:a.platform,url:a.url,username:a.username,login:a.login}))}));
          const signature=JSON.stringify(nextRows);
          if(signature!==listSignature){
            const positions=rowPositions();
            rows=nextRows;listSignature=signature;render();animateRows(positions);
          }else paintState();
        };
        const refresh = () => {
          if(disposed||busy||savingOrder)return;
          if(refreshing)return refreshing;
          const version=refreshVersion;
          refreshing=(async()=>{
            try {
              const data=await request('/v1/lan/manage/list');
              if(disposed||version!==refreshVersion)return;
              active=confirmedActive=data.active||'';notice='';
              applyCatalog(data);
            } catch { if(!disposed&&version===refreshVersion){notice='环境列表暂不可用，请切回后重试';paintState();} }
            finally {refreshing=null;}
          })();
          return refreshing;
        };
        const saveOrder=async(source,target,after)=>{
          if(disposed||busy||savingOrder||source===target)return;
          const order=environmentOrderAfterMove(rows,source.env_id,target.env_id,after);
          const changesGroup=source.group!==target.group;
          if(!changesGroup&&rows.every((row,index)=>row.env_id===order[index]))return;
          savingOrder=true;refreshVersion++;notice='';
          let moved=false,errorMessage='';
          try {
            if(changesGroup){
              await request(MANAGE+'save',{env_id:source.env_id,revision:source.revision,group:target.group,allow_duplicate_name:true});
              moved=true;
            }
            await request(MANAGE+'layout',{order});
          } catch(error) {
            errorMessage=(moved?'环境已移动，排序保存失败：':'排序未保存：')+error.message;
          } finally {
            savingOrder=false;
            if(refreshing)await refreshing;
            if(!disposed){
              environmentCatalogEvents.dispatchEvent(new Event('sidebar-order'));
              await refresh();
              if(errorMessage){notice=errorMessage;paintState();}
            }
          }
        };
        const actionKey=(env,account)=>JSON.stringify([env.env_id,account?.account_id||'']);
        const activate = async (env, account, control) => {
          if(disposed||savingOrder)return;
          const key=actionKey(env,account);
          if (busy) { queuedAction=key===inFlightKey?null:{env,account};active=env.env_id;pendingAccount=account?.account_id||'';paintState();return; }
          busy=true;inFlightKey=key;refreshVersion++;notice='';runtimeStatus.pause();
          active=env.env_id;pendingAccount=account?.account_id||'';runtimeStatus.setActive(env.env_id,account?.session_env_id||env.selected_account_session||env.env_id);paintState();
          try {
            const result=account
              ? await request('/v1/lan/manage/accounts',{env_id:env.env_id,account_id:account.account_id,action:'open'},60000)
              : await request('/v1/lan/manage/open',{env_id:env.env_id},30000);
            if(disposed)return;
            confirmedActive=env.env_id;
            confirmedSession=result.session_env_id||account?.session_env_id||env.selected_account_session||env.env_id;
            if(account)env.selected_account_session=result.session_env_id||account.session_env_id;
          } catch(e) { if(!disposed)notice=e.name==='AbortError'?'切换等待超时，请确认浏览器状态后重试':e.message||'切换失败'; }
          finally {
            busy=false;inFlightKey='';
            const next=queuedAction;queuedAction=null;
            if(!disposed){if(next){await activate(next.env,next.account);}else{active=confirmedActive;pendingAccount='';runtimeStatus.setActive(confirmedActive,confirmedSession);paintState();}}
            runtimeStatus.resume();
          }
        };
        const paintState = () => {
          if(!custom) return;
          custom.dataset.busy=String(busy);custom.setAttribute('aria-busy',String(busy));
          let message=custom.querySelector('.lan-env-sidebar-notice');
          if(notice&&!message){message=document.createElement('div');message.className='lan-env-sidebar-empty lan-env-sidebar-notice';message.setAttribute('role','alert');custom.prepend(message);}
          if(message){if(notice)message.textContent=notice;else message.remove();}
          const rowsById=new Map(rows.map(env=>[env.env_id,env]));
          custom.querySelectorAll('.lan-env-sidebar-env').forEach(button=>{
            const selected=button.dataset.envId===active;
            button.dataset.selected=String(selected);
            button.setAttribute('aria-current',String(button.dataset.envId===confirmedActive));
            button.dataset.pending=String(busy&&selected);
            const dot=button.querySelector('.lan-env-sidebar-dot');if(dot){dot.dataset.active=String(selected);dot.dataset.state=(runtime.states[button.dataset.envId]||UNKNOWN_STATUS).state;}
            const current=button.dataset.envId===confirmedActive;const badge=button.querySelector('.lan-current-badge');if(badge)badge.dataset.current=String(current);
            const env=rowsById.get(button.dataset.envId),s=runtime.states[button.dataset.envId]||UNKNOWN_STATUS,copy=statusCopy(s);
            const important=s.agent_active_count>1||s.network_warning||s.agent_warning;
            const meta=button.querySelector('.lan-env-sidebar-meta');if(meta){const text=(important?'':(env?.account_count||0)+' 个账号 · ')+copy.text;if(meta.textContent!==text)meta.textContent=text;meta.dataset.warning=String(!!s.network_warning||!!s.agent_warning);}
            button.title=(env?.display_name||button.dataset.envId)+' · '+(env?.account_count||0)+' 个账号 · '+copy.detail+(current?' · 当前':'');
          });
          custom.querySelectorAll('.lan-env-sidebar-account').forEach(button=>{
            const selected=button.dataset.envId===active;
            button.dataset.pending=String(busy&&selected&&button.dataset.accountId===pendingAccount);
            const current=button.dataset.envId===confirmedActive&&button.dataset.sessionId===confirmedSession;
            const s=runtime.states[button.dataset.sessionId]||UNKNOWN_STATUS,copy=statusCopy(s);
            const dot=button.querySelector('.lan-env-sidebar-dot');if(dot){dot.dataset.active=String(selected&&button.dataset.sessionId===rowsById.get(button.dataset.envId)?.selected_account_session);dot.dataset.state=s.state;}
            const badge=button.querySelector('.lan-current-badge');if(badge)badge.dataset.current=String(current);
            button.setAttribute('aria-current',String(current));button.setAttribute('aria-label',button.dataset.name+' · '+copy.detail+(current?' · 当前':''));button.title=button.dataset.name+' · '+copy.detail;
          });
        };
        const render = () => {
          if(!custom) return;
          clearDrag();
          custom.replaceChildren();
          if(!rows.length){const empty=document.createElement('div');empty.className='lan-env-sidebar-empty';empty.textContent=listSignature?'暂无环境':'正在读取环境…';custom.append(empty);paintState();return;}
          for(const env of rows){
            const item=document.createElement('div');item.className='lan-env-sidebar-item';item.dataset.envId=env.env_id;item.dataset.selectedSession=env.selected_account_session||'';
            const rowHeader=document.createElement('div');rowHeader.className='lan-env-sidebar-item-header';
            const handle=document.createElement('span');handle.className='lan-env-sidebar-handle';
            handle.draggable=true;handle.textContent='⠿';handle.title='拖动排序';handle.setAttribute('aria-hidden','true');
            handle.addEventListener('dragstart',event=>{
              if(busy||savingOrder){event.preventDefault();return;}
              clearDrag();dragSource=item;item.dataset.dragging='true';
              event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',env.env_id);
            });
            handle.addEventListener('dragend',clearDrag);
            const dropAfter=event=>{const bounds=item.getBoundingClientRect();return event.clientY>bounds.top+bounds.height/2;};
            item.addEventListener('dragover',event=>{
              if(!dragSource||dragSource===item||busy||savingOrder)return;
              event.preventDefault();event.dataTransfer.dropEffect='move';
              if(dropTarget!==item){clearDrop();dropTarget=item;}
              const edge=dropAfter(event)?'after':'before';
              if(item.dataset.drop!==edge)item.dataset.drop=edge;
            });
            item.addEventListener('dragleave',event=>{if(dropTarget===item&&!(event.relatedTarget instanceof Node&&item.contains(event.relatedTarget)))clearDrop();});
            item.addEventListener('drop',event=>{
              if(!dragSource||dragSource===item||busy||savingOrder)return;
              event.preventDefault();
              const source=rows.find(row=>row.env_id===dragSource.dataset.envId);
              const after=dropTarget===item?item.dataset.drop==='after':dropAfter(event);
              clearDrag();
              if(source)void saveOrder(source,env,after);
            });
            const button=document.createElement('button');button.type='button';button.className='lan-env-sidebar-env';button.dataset.envId=env.env_id;button.setAttribute('aria-current',String(env.env_id===active));button.title=environmentLabel(env);button.dataset.pending=String(busy&&env.env_id===active);
            const title=document.createElement('span');title.className='lan-env-sidebar-name';appendIcon(title,'environment');const name=document.createElement('span');name.textContent=env.display_name||env.env_id;const dot=document.createElement('i');dot.className='lan-env-sidebar-dot';dot.dataset.active=String(env.env_id===active);dot.setAttribute('aria-hidden','true');const badge=document.createElement('span');badge.className='lan-current-badge';badge.textContent='当前';title.append(name,badge,dot);
            const meta=document.createElement('small');meta.className='lan-env-sidebar-meta';meta.textContent=(env.env_id===env.display_name?'':env.env_id+' · ')+(env.account_count||0)+' 个账号';button.append(title,meta);button.addEventListener('click',()=>activate(env,null,button));rowHeader.append(handle,button);item.append(rowHeader);
            if(env.accounts?.length){const accounts=document.createElement('div');accounts.className='lan-env-sidebar-accounts';for(const account of env.accounts){const row=document.createElement('button');row.type='button';row.className='lan-env-sidebar-account';row.dataset.envId=env.env_id;row.dataset.accountId=account.account_id;row.dataset.sessionId=account.session_env_id||'';row.title=[account.platform,account.username||account.login].filter(Boolean).join(' · ');row.dataset.pending=String(busy&&env.env_id===active&&account.account_id===pendingAccount);appendIcon(row,accountIconKey(account));const mark=document.createElement('i');mark.className='lan-env-sidebar-dot';mark.dataset.active=String(env.env_id===active&&account.session_env_id===env.selected_account_session);mark.setAttribute('aria-hidden','true');const label=document.createElement('span');label.textContent=[account.platform,account.username||account.login].filter(Boolean).join(' · ')||account.account_id;row.dataset.name=label.textContent;const badge=document.createElement('span');badge.className='lan-current-badge';badge.textContent='当前';row.append(label,badge,mark);row.addEventListener('click',()=>activate(env,account,row));accounts.append(row);}item.append(accounts);}
            custom.append(item);
          }
          paintState();
        };
        const setMode = value => {
          const nextMode=!!value,changed=nextMode!==mode;mode=nextMode;
          const header=boundHeader,list=boundList;
          if(boundLabel){const label=mode?'我的环境':originalLabel;if(boundLabel.textContent!==label)boundLabel.textContent=label;}
          boundRoot?.setAttribute('data-lan-env-mode',String(mode));
          const toggle=header?.querySelector('.lan-env-sidebar-toggle');
          if(toggle){const label=mode?'切回工作区会话':'切换到我的环境';toggle.setAttribute('aria-label',label);toggle.title=label;toggle.setAttribute('aria-pressed',String(mode));}
          if(list)list.style.display=mode?'none':originalListDisplay;
          if(mode){
            if(!custom){custom=document.createElement('div');custom.className='lan-env-sidebar-view';custom.setAttribute('aria-label','环境和账号');}
            if(custom.parentElement!==boundRoot)list.before(custom);
            custom.hidden=false;
            if(changed){render();refresh();}
          }
          else if(custom){clearDrag();custom.hidden=true;}
          syncStatus();
          try{sessionStorage.setItem('lan-env-sidebar-mode',mode?'envs':'sessions')}catch{}
        };
        const unbind=()=>{
          clearDrag();custom?.remove();
          if(boundList)boundList.style.display=originalListDisplay;
          if(boundLabel?.textContent==='我的环境')boundLabel.textContent=originalLabel;
          boundHeader?.querySelector('.lan-env-sidebar-create')?.remove();
          boundHeader?.querySelector('.lan-env-sidebar-toggle')?.remove();
          boundHeader?.removeAttribute('data-lan-env-header');
          boundRoot?.removeAttribute('data-lan-env-mode');
          boundRoot=boundHeader=boundList=boundLabel=null;
        };
        const bind = () => {
          const sidebar=document.querySelector('.mP3x-q_sidebarCol')||findPart(document,'sidebarCol');
          const legacyRoot=document.querySelector('.GAkraW_root');
          const header=legacyRoot?findPart(legacyRoot,'sectionHeader'):sidebar?findPart(sidebar,'sectionHeader'):null;
          const root=legacyRoot||header?.parentElement;
          const list=root?findPart(root,'listArea',':scope > '):null;
          if(!header||!list){if(boundRoot){unbind();mode=false;syncStatus();}return;}
          if(root!==boundRoot||header!==boundHeader||list!==boundList){
            unbind();boundRoot=root;boundList=list;originalListDisplay=list.style.display;
            boundLabel=findPart(header,'sectionLabel');originalLabel=boundLabel?.textContent||'';
            header.setAttribute('data-lan-env-header','');
          }
          if(header!==boundHeader){boundHeader=header;const toggle=document.createElement('button');toggle.type='button';toggle.className='lan-env-sidebar-toggle';toggle.setAttribute('aria-label','切换到我的环境');toggle.title='切换到我的环境';const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('fill','none');svg.setAttribute('aria-hidden','true');const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d','M7 15H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v2M11 9h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-8a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2Z');path.setAttribute('stroke','currentColor');path.setAttribute('stroke-width','1.7');path.setAttribute('stroke-linecap','round');path.setAttribute('stroke-linejoin','round');svg.append(path);toggle.append(svg);toggle.addEventListener('click',()=>setMode(!mode));if(boundLabel)boundLabel.after(toggle);else header.append(toggle);}
          if(!header.querySelector('.lan-env-sidebar-create')){
            const original=header.querySelector('button[aria-label="添加工作区"]');
            if(original){const wrap=document.createElement('div');wrap.className='lan-env-sidebar-create';const create=original.cloneNode(true);create.setAttribute('aria-label','新建环境');create.title='新建环境';create.removeAttribute('aria-expanded');create.addEventListener('click',event=>{event.stopPropagation();openEnvironmentCreator();});wrap.append(create);header.append(wrap);}
          }
          const saved=(()=>{try{return sessionStorage.getItem('lan-env-sidebar-mode')==='envs'}catch{return false}})();
          setMode(mode||saved);
        };
        const observer=new MutationObserver(records=>{
          // Streaming conversation updates cannot change a connected sidebar.
          if(observerQueued || (boundHeader?.isConnected && boundList?.isConnected &&
              !records.some(record=>boundHeader.contains(record.target))))return;
          observerQueued=requestAnimationFrame(()=>{observerQueued=0;bind();});
        });
        observer.observe(document.body,{childList:true,subtree:true});
        const onVisibility=()=>{syncStatus();if(document.visibilityState==='visible'&&mode&&!busy)refresh();};
        document.addEventListener('visibilitychange',onVisibility);
        const onImported=()=>{if(mode)refresh();};window.addEventListener('lan-env-imported',onImported);
        const onCatalogUpdated=event=>{if(disposed||savingOrder)return;refreshVersion++;notice='';applyCatalog(event.detail);};
        environmentCatalogEvents.addEventListener('updated',onCatalogUpdated);
        bind();
        return()=>{disposed=true;unsubscribeStatus?.();queuedAction=null;controllers.forEach(controller=>controller.abort());observer.disconnect();document.removeEventListener('visibilitychange',onVisibility);window.removeEventListener('lan-env-imported',onImported);environmentCatalogEvents.removeEventListener('updated',onCatalogUpdated);if(observerQueued)cancelAnimationFrame(observerQueued);style.remove();unbind();};
      }, 'lan-seats: environment and account sidebar switcher');
    }


    // Theme is an optional DSH service. Keep all DSH-specific behavior here
    // so an upgrade without this service can still mount My Environments.
    function installBrowserTheme(ctx) {
      if (window.top !== window || location.protocol !== 'http:' || location.hostname !== '127.0.0.1') return;
      let last = '';
      let channel = '';
      let disposed = false;
      let usingService = false;
      const valid = value => value === 'light' || value === 'dark' || value === 'system';
      const notify = message => console.info('LAN_OVERLAY_UI:' + JSON.stringify(message));
      const send = preference => {
        if (disposed || last === preference) return;
        last = preference;
        if (channel) notify(preference
          ? {action: 'theme', preference, channel} : {action: 'theme-detach', channel});
      };
      const connect = event => {
        if (!event.isTrusted || event.source !== null || typeof event.data !== 'string') return;
        const id = /^LAN_BROWSER_THEME:([0-9A-F]{32})$/i.exec(event.data)?.[1];
        if (!id || channel || disposed) return;
        channel = id;
        if (last) notify({action: 'theme', preference: last, channel});
      };
      // DSH also publishes its preference on the root during boot. Never
      // infer it from matchMedia: Chromium itself supplies that value.
      const readDocument = () => {
        if (usingService) return;
        const mode = document.documentElement.getAttribute('data-ds-theme-source');
        send(valid(mode) ? mode : '');
      };
      ctx.effect(() => {
        // Only BlueBean's native main-frame reply enables the connection.
        // A standalone DSH tab has no listener and needs no retry timer.
        window.addEventListener('message', connect);
        notify({action: 'theme-connect'});
        const observer = new MutationObserver(readDocument);
        observer.observe(document.documentElement, {attributes: true, attributeFilter: ['data-ds-theme-source']});
        readDocument();
        return () => {
          window.removeEventListener('message', connect);
          observer.disconnect();
          send('');
          channel = '';
          disposed = true;
        };
      }, 'lan-seats: browser appearance');

      if (typeof ctx.inject !== 'function') return;
      ctx.inject(['theme'], scope => {
        if (typeof scope.theme?.getTheme !== 'function') return;
        const sync = snapshot => {
          // Preserve "system" even if its current palette equals "light" or
          // "dark". Custom DSH themes can supply a resolved palette instead.
          const preference = snapshot?.preference;
          const palette = snapshot?.active?.colorScheme;
          const mode = valid(preference) ? preference :
            typeof preference === 'string' && preference && (palette === 'light' || palette === 'dark') ? palette : '';
          usingService = !!mode;
          if (mode) send(mode);
          else readDocument();
        };
        scope.on('theme/change', sync);
        scope.effect(() => {
          try { sync(scope.theme.getTheme()); } catch { readDocument(); }
          return () => {
            usingService = false;
            readDocument();
          };
        }, 'lan-seats: DSH theme subscription');
      });
    }

    // The renderer remains wide; the browser clips only its visible native
    // surface and input area. All three UI states stay in the same WebContents.
    function installOverlayHost(ctx) {
      ctx.effect(() => {
        document.getElementById('lan-sidebar-only')?.remove();
        document.getElementById('lan-conversation-hidden')?.remove();
        document.getElementById('lan-conversation-shadow')?.remove();
        document.documentElement.removeAttribute('data-lan-collapsed');

        const shadowStyle = document.createElement('style');
        shadowStyle.id = 'lan-conversation-shadow';
        shadowStyle.textContent = `
          .mP3x-q_centerCol {
            position: relative !important;
            z-index: 1 !important;
            border-right: 1px solid rgba(15, 23, 42, 0.08) !important;
            box-shadow: 9px 0 26px -5px rgba(15, 23, 42, 0.20),
                        0 8px 24px -8px rgba(15, 23, 42, 0.16) !important;
          }
        `;
        (document.head || document.documentElement).append(shadowStyle);

        let lastState = '';
        let observed = null;
        let queued = 0;
        const sidebar = () => document.querySelector('.mP3x-q_sidebarCol, [class$="_sidebarCol"], [class*="_sidebarCol "]');
        const dialogSelector = '[role="dialog"], [role="alertdialog"], [aria-modal="true"], dialog[open]';
        const promptSelector = '[class$="_confirmation"], [class$="_dialog"], [class$="_modal"]';
        const permissionPrompt = /确认启用完全权限|启用完全权限|full access|enable full permissions/i;
        const visible = element => element.getClientRects().length > 0 &&
          getComputedStyle(element).visibility !== 'hidden';
        // DSH's optional account step remembers completion only for the
        // current page. Remember an explicit deferral on this origin only.
        // Do not inspect inputs or dismiss consent, retry or authorization UI.
        const deferredKey = 'lan-dsh-setup-deferred-v1';
        const dialogButtons = dialog => Array.from(dialog.querySelectorAll('button'));
        function accountOffer(dialog) {
          if (!dialog.matches('[role="dialog"]') || dialog.querySelector('input,select,textarea')) return null;
          const heading = dialog.querySelector('h2')?.textContent.trim();
          if (heading !== '开始使用' && heading !== 'Get started') return null;
          const buttons = dialogButtons(dialog);
          if (buttons.length !== 3 || buttons.some(b => b.disabled)) return null;
          const matches = (zh, en) => buttons.some(b => [zh, en].includes(b.textContent.trim()));
          if (!matches('登录', 'Sign in') || !matches('添加 API Key', 'Add API Key')) return null;
          return buttons.find(b => ['关闭', 'Close'].includes(b.getAttribute('aria-label'))) || null;
        }
        let deferStartupOffer = false;
        try { deferStartupOffer = localStorage.getItem(deferredKey) === '1'; } catch {}
        const startupDeadline = performance.now() + 30000;
        const endStartup = () => { deferStartupOffer = false; };
        function rememberChoice(button) {
          const dialog = button?.closest('[role="dialog"]');
          if (!dialog) return;
          const close = accountOffer(dialog);
          const label = button.textContent.trim();
          try {
            if (close === button || (['稍后配置', 'Configure later'].includes(label) &&
                dialog.querySelector('input[type="password"]') &&
                /API Key/i.test(dialog.querySelector('h1,h2,h3,[role="heading"]')?.textContent || ''))) {
              localStorage.setItem(deferredKey, '1');
            } else if (close) {
              localStorage.removeItem(deferredKey);
            }
          } catch {} // Restricted storage should leave official setup unchanged.
        }
        let shellRoot = null;
        let modal = false;
        function hasModal(rail) {
          const dialogs = Array.from(document.querySelectorAll(dialogSelector)).filter(visible);
          if (dialogs.length) {
            if (deferStartupOffer) {
              endStartup();
              const close = dialogs.length === 1 && performance.now() <= startupDeadline &&
                accountOffer(dialogs[0]);
              if (close && visible(close)) {
                // Use only the vendor's own close control, once. If it
                // doesn't close, present the dialog on the next frame.
                close.click();
                if (!queued) queued = requestAnimationFrame(() => { queued = 0; bind(); send('ready'); });
                return false;
              }
            }
            return true;
          }
          // Older confirmation panels have no dialog role. Look only at
          // popup surfaces, never read or lay out the conversation transcript.
          const panels = new Set([...document.querySelectorAll(promptSelector), ...document.body.children]);
          for (const panel of panels) {
            if ((rail && panel.contains(rail)) || !visible(panel)) continue;
            if (!panel.matches(promptSelector) && getComputedStyle(panel).position !== 'fixed') continue;
            if (permissionPrompt.test(panel.textContent || '')) return true;
          }
          return false;
        }
        const send = (action) => {
          const rail = observed?.isConnected ? observed : sidebar();
          const width = Math.round(rail?.getBoundingClientRect().width || 280);
          shellRoot = document.querySelector('.GAkraW_root') ||
            rail?.querySelector('[class$="_sectionHeader"], [data-lan-env-header]') || null;
          const shell = !!(rail && shellRoot);
          modal = hasModal(rail);
          const state = JSON.stringify({action, sidebar_width: width, shell_ready: shell, modal_visible: modal});
          if (action === 'ready' && state === lastState) return;
          lastState = state;
          console.info('LAN_OVERLAY_UI:' + state);
        };
        const resize = new ResizeObserver(() => send('ready'));
        const bind = () => {
          const current = sidebar();
          if (current !== observed) {
            resize.disconnect();
            observed = current;
            if (current) resize.observe(current);
          }
        };
        const mountObserver = new MutationObserver(records => {
          if (queued) return;
          // Divider previews change only the column's inline width. They do
          // not need the shell and permission-dialog scan on every drag frame.
          if (records.every(record => record.attributeName === 'style' &&
              record.target.matches('.mP3x-q_frame') &&
              record.target.querySelector(':is(.lan-conversation-resize,.lan-file-preview-resize)[data-dragging=true]'))) return;
          // While DSH streams text into a mounted shell, only changes that
          // could introduce or reveal a popup need another geometry pass.
          if (observed?.isConnected && shellRoot?.isConnected && !modal &&
              !records.some(record => {
                const node = record.target;
                if (node === document.body || node.parentElement === document.body ||
                    node.closest(dialogSelector + ',' + promptSelector)) return true;
                if (record.type === 'attributes') {
                  return !!node.querySelector(dialogSelector + ',' + promptSelector);
                }
                return Array.from(record.addedNodes).some(child => child.nodeType === 1 &&
                  (child.matches(dialogSelector + ',' + promptSelector) ||
                   child.querySelector(dialogSelector + ',' + promptSelector)));
              })) return;
          queued = requestAnimationFrame(() => { queued = 0; bind(); send('ready'); });
        });
        mountObserver.observe(document.body, {childList: true, subtree: true, attributes: true,
          attributeFilter: ['class', 'style', 'open', 'aria-modal', 'role', 'hidden']});
        const onClick = (event) => {
          const target = event.target instanceof Element ? event.target : event.target?.parentElement;
          if (!target) return;
          if (event.isTrusted) {
            endStartup();
            rememberChoice(target.closest('button'));
          }
          // Capture the plugin entry before DSH can navigate away from chat.
          // The main slot below is only a compatibility path on older hosts.
          const entry=target.closest('nav button[aria-label="我的环境"],[role=menuitem]');
          if (entry && (entry.getAttribute('aria-label')==='我的环境'||
                       entry.textContent?.trim()==='我的环境')) {
            if(typeof openEnvironmentWorkspace==='function'&&openEnvironmentWorkspace()){
              event.preventDefault();
              event.stopImmediatePropagation();
              return;
            }
            send('expand');
            return;
          }
          // Ignore the first click while the DSH shell is mounting.  Without a
          // rightbar opened yet, the shell's transient conversation controls can
          // otherwise emit an expand event before the environment panel mounts.
          if (!shellRoot?.isConnected) return;
          // DSH owns every click inside its panel, including conversation padding.
          // Only the native host's click-away handler on the browsing page dismisses it.
          if (observed?.contains(target)) {
            // Sidebar width and conversation visibility are independent.
            if (target.closest('button[aria-keyshortcuts="Control+Alt+B"]')) return;
            // Environment shortcuts switch browser sessions without opening the DSH conversation pane.
            // Switching environment/account is not opening the management panel.
            if (target.closest('.lan-env-sidebar-toggle, .lan-env-sidebar-env, .lan-env-sidebar-account, .lan-env-sidebar-create')) return;
            if (target.closest('[class*="sessionRow"], [class*="projectRow"], nav, button')) {
              send('expand');
            }
          }
        };
        document.addEventListener('pointerdown', endStartup, true);
        document.addEventListener('keydown', endStartup, true);
        document.addEventListener('click', onClick, true);
        bind();
        send('ready');
        return () => {
          document.removeEventListener('pointerdown', endStartup, true);
          document.removeEventListener('keydown', endStartup, true);
          document.removeEventListener('click', onClick, true);
          mountObserver.disconnect();
          resize.disconnect();
          if (queued) cancelAnimationFrame(queued);
          shadowStyle.remove();
          if(typeof closeEnvironmentWorkspace==='function')closeEnvironmentWorkspace();
        };
      }, 'lan-seats: native overlay viewport');
    }

    function apply(ctx) {
      installProductInfo(ctx);
      installOverlayHost(ctx);
      installBrowserTheme(ctx);
      installEnvScopePicker(ctx);
      installConversationDockToggle(ctx);
      installSidebarEnvSwitcher(ctx);

      if (ctx.slots && typeof ctx.slots.inject === 'function') {
        ctx.slots.inject('main', function* () {
          yield ctx.slots.register({ name: 'main', key: 'lan-envs' }, LanEnvPanel);
        });
        ctx.slots.inject('sidebar.panellist', function* () {
          yield ctx.slots.register(
            { name: 'sidebar.panellist', id: 'lan-envs', order: 5, label: '我的环境' },
            LanGlyph,
          );
        });
        return;
      }
      ctx.slots.register({ name: 'main', key: 'lan-envs' }, LanEnvPanel);
      ctx.slots.register({ name: 'sidebar.panellist', id: 'lan-envs', order: 5, label: '我的环境' },
                         LanGlyph);
    }

    exports.inject = ['slots'];
    exports.apply = apply;
    return module.exports;
  },
});
