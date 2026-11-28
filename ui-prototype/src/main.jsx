import {AccountModal} from './Account';
import {PortalResult} from './AuthSettings';
import {matchesRecordSearch} from './recordSearch.mjs';
import {ViewSettings,useCardDisplay,cardDisplayProps} from './ViewSettings';
import {AppInput} from './FormFields';
import {AnalyticsPage} from './Analytics';
import {BrowserAccessPage} from './BrowserAccess';
import {UpdateModal} from './Updates';
import {Chrome,Download,RefreshCw,Settings} from 'lucide-react';
import {confirmAction} from './ConfirmDialog';
import {VaultPage} from './Vault';
import {TransferModal, Modal} from './Transfer';
import {serviceIcons} from './serviceIcons';
import {ScanMetrics} from './ScanMetrics';
import {QuickScan} from './QuickScan';
import {ScanHistory} from './ScanHistory';
import React, {useState, useEffect, useRef, useMemo, useCallback} from 'react';
import {createRoot} from 'react-dom/client';
import {motion, AnimatePresence, MotionConfig} from 'motion/react';
import {LayoutGrid, Star, Network, Settings2, Search, ArrowUpRight, ChevronRight, ChevronDown, Plus, Sun, Moon, Command, Activity, Radar, Server, X, Check, FolderOpen, Code2, Bot, Shield, Play, Pause, Grid2X2, List, SlidersHorizontal, Globe, HardDrive, Box, Cpu, Terminal, Sparkles, Copy, ArrowRight, Layers, Menu, Radio, RotateCcw} from 'lucide-react';
import '@fontsource-variable/manrope';
import './style.css';
import {api} from './api';
import {scanProgress,currentScanJob} from './scanProgress.js';
import {Setup} from './Setup';
import {DevicesPage,ProtocolFilter,ServiceAction} from './Infrastructure';
import {SettingsPage,Login} from './Settings';
import {NotesPage} from './Resources';
import {ServiceEditor} from './ServiceEditor';
import {HostNameEditor} from './HostNameEditor';
import {ServiceGroups} from './ServiceGroups';
import {GroupBoard} from './GroupBoard';
import {MoveService} from './MoveService';
import {MoreHorizontal,FolderInput} from 'lucide-react';
import {HostScan} from './HostScan';
import {ServiceCard} from './ServiceCard';
import {ServiceDetail} from './ServiceDetail';
import {firstGroupByService} from './collectionIndexes.mjs';

const definitions=[
 [/proxmox/i,'Proxmox','Виртуальные машины и контейнеры',Server,'orange'],
 [/grafana/i,'Grafana','Метрики вашей инфраструктуры',Activity,'orange'],
 [/git/i,'Gitea','Репозитории и совместная разработка',Code2,'green'],
 [/file.?browser|file browser/i,'File Browser','Ваши файлы. Всегда под рукой.',FolderOpen,'blue'],
 [/open webui/i,'Open WebUI','Пространство для локального ИИ',Bot,'purple'],
 [/coder/i,'Local Coder','Среда разработки в браузере',Terminal,'blue'],
 [/heimdall/i,'Heimdall','Домашняя панель приложений',Layers,'purple'],
 [/openvpn/i,'OpenVPN','Управление VPN-подключениями',Shield,'green'],
 [/jackett/i,'Jackett','Поиск и индексирование медиа',Play,'pink'],
 [/qnap/i,'Сетевое хранилище','Веб-интерфейс хранилища',HardDrive,'blue'],
 [/охлаждение|psu/i,null,'Управление домашним оборудованием',Cpu,'green'],
 [/uvicorn|caddy|incredibuild/i,null,'Веб-сервис домашней сети',Box,'slate']
];
function decorate(s){const d=definitions.find(d=>d[0].test(s.name));return {...s,title:s.name.replaceAll('"',''),desc:s.description||d?.[2]||(s.protocol==='tcp'?'Обнаруженный TCP-сервис':'Сервис домашней сети'),Icon:serviceIcons[s.icon]?.Icon||d?.[3]||Globe,color:d?.[4]||'slate'};}
function read(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}}
const preferred=['Proxmox','Gitea','Open WebUI','File Browser','Grafana','Local Coder','Heimdall','OpenVPN'];
function App(){
 const [cardDisplay,setCardDisplay]=useCardDisplay('apps');
 const [browserSettingsOpen,setBrowserSettingsOpen]=useState(false),[updatesOpen,setUpdatesOpen]=useState(false),[accountOpen,setAccountOpen]=useState(false);
 const [credentialService,setCredentialService]=useState(null),[transferOpen,setTransferOpen]=useState(false);
 const [quickScan,setQuickScan]=useState({});
 const [deviceFilter,setDeviceFilter]=useState(null);
 const [moveService,setMoveService]=useState(null);
 const [scanHost,setScanHost]=useState(null);
 const [hostNames,setHostNames]=useState([]),[hostEditor,setHostEditor]=useState(null);
 const [collapsedHosts,setCollapsedHosts]=useState(()=>{const saved=read('nd-collapsed-hosts',[]);return Array.isArray(saved)?saved:[]});
 useEffect(()=>{localStorage.setItem('nd-collapsed-hosts',JSON.stringify(collapsedHosts))},[collapsedHosts]);
 const hostNamesByHost=useMemo(()=>new Map(hostNames.map(h=>[h.host,h.name])),[hostNames]);
 const hostName=useCallback(host=>hostNamesByHost.get(host)||host,[hostNamesByHost]);
 const [searchCollapsedHosts,setSearchCollapsedHosts]=useState([]);
 const isHostCollapsed=host=>(filtering?searchCollapsedHosts:collapsedHosts).includes(host);
 const toggleHost=host=>(filtering?setSearchCollapsedHosts:setCollapsedHosts)(items=>items.includes(host)?items.filter(h=>h!==host):[...items,host]);
 const [setup,setSetup]=useState(false);
 const [groupMode,setGroupMode]=useState(()=>['ip','manual','tiles'].includes(read('nd-group-mode','ip'))?read('nd-group-mode','ip'):'ip');
 useEffect(()=>{localStorage.setItem('nd-group-mode',JSON.stringify(groupMode))},[groupMode]);
 const [manualGroups,setManualGroups]=useState([]),[groupEditor,setGroupEditor]=useState(false);
 const [config,setConfig]=useState(null),[auth,setAuth]=useState(null),[jobs,setJobs]=useState([]),[discovery,setDiscovery]=useState(null),[busy,setBusy]=useState(false),[editor,setEditor]=useState(null),[network,setNetwork]=useState(null),[clock,setClock]=useState(new Date());
 const [protocol,setProtocol]=useState('all');
 const [apps,setApps]=useState([]),[error,setError]=useState(false),[loaded,setLoaded]=useState(false);
 const [section,setSection]=useState(()=>{try{const saved=sessionStorage.getItem('nd-section');return ['apps','favorites','devices','network','notes','keys','about','settings','analytics','browser'].includes(saved)?saved:'apps'}catch{return 'apps'}}),[query,setQuery]=useState(''),[view,setView]=useState('grid'),[sort,setSort]=useState('manual');
 useEffect(()=>setSearchCollapsedHosts([]),[query,deviceFilter,protocol,section]);
 const [favorites,setFavorites]=useState(()=>read('nd-prototype-favorites',[])),[dark,setDark]=useState(()=>read('nd-prototype-dark',false));
 const [detail,setDetail]=useState(null),[settings,setSettings]=useState(false),[mobile,setMobile]=useState(false),[toast,setToast]=useState('');
 const activeJob=jobs.find(j=>['pending','running'].includes(j.status));
 const scanning=!!activeJob,latestJob=currentScanJob(jobs,clock),scanView=scanProgress(latestJob,clock),progress=scanView.percent,scanFinished=latestJob?.status==='completed';
 const search=useRef(null),dialog=useRef(null),refreshInFlight=useRef(new Map()),refreshSnapshots=useRef(new Map());
 async function refresh(){
  const handlers={
   '/services':rows=>{setApps(rows.map(decorate));setFavorites(rows.filter(x=>x.pinned).map(x=>x.id))},
   '/scans':setJobs,
   '/hosts':setHostNames,
   '/service-groups':setManualGroups,
   '/discovery/status':setDiscovery
  };
  const results=await Promise.allSettled(Object.entries(handlers).map(([path,accept])=>{
   if(refreshInFlight.current.has(path))return refreshInFlight.current.get(path);
   const work=api(path).then(data=>{const snapshot=JSON.stringify(data);if(refreshSnapshots.current.get(path)!==snapshot){refreshSnapshots.current.set(path,snapshot);accept(data)}}).finally(()=>refreshInFlight.current.delete(path));
   refreshInFlight.current.set(path,work);
   return work;
  }));
  setError(results.filter(r=>r.status==='rejected').map(r=>r.reason.message).join(' · ')||false);
  setLoaded(true);
 }
 async function load(){try{const state=await api('/auth/setup');setSetup(state.setup_required);if(state.setup_required){setAuth(false);return;}const user=await api('/auth/me');setAuth(user);const c=await api('/settings');setConfig(c);setDark(c.theme!=='light');await refresh()}catch(e){setError(e.message)}}
 useEffect(()=>{const logout=()=>setAuth(false);window.addEventListener('netdash-auth',logout);load();return()=>window.removeEventListener('netdash-auth',logout)},[]);
 useEffect(()=>{if(!auth)return;const visibleRefresh=()=>{if(!document.hidden)refresh()};const id=setInterval(visibleRefresh,scanning?2000:10000);document.addEventListener('visibilitychange',visibleRefresh);return()=>{clearInterval(id);document.removeEventListener('visibilitychange',visibleRefresh)}},[auth,scanning]);
 useEffect(()=>{if(!auth)return;const id=setInterval(()=>{if(!document.hidden){const now=new Date();setClock(previous=>scanning||Math.floor(previous.getTime()/60000)!==Math.floor(now.getTime()/60000)?now:previous)}},1000);return()=>clearInterval(id)},[auth,scanning]);
 useEffect(()=>{if(!config)return;document.documentElement.dataset.palette=config.theme;document.title=config.title||'NodeDeck';document.documentElement.style.setProperty('--accent',config.accent_color||'#22c55e');let icon=document.querySelector('link[rel="icon"]');if(!icon){icon=document.createElement('link');icon.rel='icon';document.head.append(icon)}icon.href=config.favicon_url||'/static/favicon.svg';if(config.show_network)api('/network').then(setNetwork).catch(e=>setToast(e.message))},[config]);
 async function theme(){try{const c=await api('/settings','PATCH',{theme:dark?'light':'midnight'});setConfig(c);setDark(c.theme!=='light')}catch(e){setToast(e.message)}}
 useEffect(()=>{localStorage.setItem('nd-prototype-dark',JSON.stringify(dark));document.documentElement.dataset.theme=dark?'dark':'light'},[dark]);
 useEffect(()=>{localStorage.setItem('nd-prototype-favorites',JSON.stringify(favorites))},[favorites]);
 useEffect(()=>{if(!toast)return;const t=setTimeout(()=>setToast(''),3000);return()=>clearTimeout(t)},[toast]);
 useEffect(()=>{const fn=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='k'){e.preventDefault();search.current?.focus()}if(e.key==='Escape'&&!document.querySelector('dialog[open]')){setMobile(false)}};window.addEventListener('keydown',fn);return()=>window.removeEventListener('keydown',fn)},[]);
 useEffect(()=>{if(settings){const prior=document.activeElement;dialog.current?.showModal();return()=>{dialog.current?.close();prior?.focus()}}},[settings]);
 const toggleFavorite=async id=>{try{await api('/services/'+id,'PATCH',{pinned:!favorites.includes(id)});await refresh()}catch(e){setToast(e.message)}};
 useEffect(()=>{try{sessionStorage.setItem('nd-section',section)}catch{}},[section]);
 const navigate=async id=>{if(section==='settings'&&document.querySelector('[data-settings-dirty="true"]')&&!await confirmAction({title:'Выйти без сохранения?',message:'Изменения настроек будут потеряны.',confirmLabel:'Выйти',destructive:false}))return;setSection(id);setDeviceFilter(null);setMobile(false);setQuery('');setProtocol('all')};
 const groupsByService=useMemo(()=>firstGroupByService(manualGroups),[manualGroups]);
 const groupsById=useMemo(()=>new Map(manualGroups.map(g=>[g.id,g])),[manualGroups]);
 const filtered=useMemo(()=>apps.map(a=>({...a,manualGroup:groupsByService.get(a.id)})).filter(a=>(!deviceFilter||a.host===deviceFilter.host)&&(protocol==='all'||a.protocol===protocol)&&(section==='favorites'||config?.home_show_discovered_apps||!a.auto_discovered||a.pinned)&&(config?.default_access_filter!=='public'||!a.has_login)&&(config?.default_access_filter!=='login'||a.has_login)&&(config?.default_access_filter!=='wol'||a.wol_enabled)&&(config?.default_access_filter!=='pinned'||a.pinned)&&(section!=='favorites'||favorites.includes(a.id))&&matchesRecordSearch(a.id,`${a.title} ${a.name} ${a.host} ${hostName(a.host)} ${a.manualGroup?.name||''} ${groupsById.get(a.manualGroup?.parent_id)?.name||''} ${a.port}`,query)).sort((a,b)=>sort==='name'?a.title.localeCompare(b.title,'ru'):sort==='host'?a.host.localeCompare(b.host,undefined,{numeric:true}):(preferred.indexOf(a.title)<0?99:preferred.indexOf(a.title))-(preferred.indexOf(b.title)<0?99:preferred.indexOf(b.title))),[apps,manualGroups,groupsByService,groupsById,hostNamesByHost,deviceFilter,protocol,section,config,favorites,query,sort]);
 const filtering=!!deviceFilter||!!query||protocol!=='all'||section==='favorites'||filtered.length<apps.length;
 const hostCount=new Set(apps.map(a=>a.host)).size;
 async function repeatScan(id){if(busy||scanning)return;setBusy(true);try{await api('/scans/'+id+'/repeat','POST');await refresh()}catch(e){setToast(e.message)}finally{setBusy(false)}}
 async function startScan(options){if(busy)return;setBusy(true);try{if(scanning){await api('/scan/'+activeJob.id+'/cancel','POST')}else{await api('/scan','POST',{...options,full_scan:false})}await refresh()}catch(e){setToast(e.message)}finally{setBusy(false)}}
 const closeModal=()=>{setDetail(null);setSettings(false)};
 useEffect(()=>{const close=e=>{if(e.type==='keydown'&&e.key!=='Escape')return;document.querySelectorAll('.card-menu[open],.availability[open]').forEach(menu=>{if(e.type==='keydown'||!menu.contains(e.target))menu.removeAttribute('open')})};document.addEventListener('pointerdown',close);document.addEventListener('keydown',close);return()=>{document.removeEventListener('pointerdown',close);document.removeEventListener('keydown',close)}},[]);
 async function checkAvailability(ids){
  try{const result=await api('/services/health-check','POST',{service_ids:ids});setToast(result.skipped?'Проверка уже выполняется':'Проверка запущена');await refresh()}catch(e){setToast(e.message)}
 }
 const renderCard=(a,i)=><ServiceCard setCredentialService={config?.show_vault ? setCredentialService : undefined} groups={manualGroups} key={a.id} app={a} index={i} {...{favorites,toggleFavorite,setDetail,setEditor,checkAvailability,setMoveService,scanning,setScanHost,setToast}}/>;
 if(setup)return <Setup onComplete={load}/>;
 if(auth===false)return <Login onLogin={load}/>;
 if(!config)return <div className="empty"><Radar/><h2>{error||'Подключаем ваше пространство…'}</h2><button onClick={load} className="secondary-button">Повторить</button></div>;
 return <MotionConfig reducedMotion="user"><div className={`shell density-${config.services_columns} cards-${config.card_style} favorites-${config.pinned_card_size} section-${section}`}><style>{config.custom_css||''}</style>
 <aside className={`sidebar ${mobile?'mobile-open':''}`}>
  <a className="brand" href="#" onClick={e=>{e.preventDefault();navigate('apps')}}><span className="brand-mark">{config.use_custom_logo&&config.custom_logo_url?<img src={config.custom_logo_url} alt=""/>:<Network size={22} aria-hidden="true"/>}</span>NodeDeck</a>
  <nav>{[[LayoutGrid,'Приложения','apps',apps.length],[Star,'Избранное','favorites',favorites.length],[Server,'Устройства','devices',null],[Network,'Обзор сети','network',null],[Activity,'Аналитика','analytics',null],...(config.show_notes?[[FolderOpen,'Заметки','notes',null]]:[]),...(config.show_vault?[[Shield,'Хранилище','keys',null],[Chrome,'Расширение','browser',null]]:[]),...(config.show_about?[[Layers,'О проекте','about',null]]:[])].map(([Icon,title,id,count])=><button key={id} className={`nav-item ${section===id?'active':''}`} onClick={()=>navigate(id)}><Icon size={19}/><span>{title}</span>{count!==null&&<em>{count}</em>}</button>)}</nav>
  <div className="sidebar-bottom"><button className="nav-item" onClick={()=>navigate('settings')}><Settings2 size={18}/>Настройки</button><div className="sidebar-plugin-row"><a className="nav-item" href="/api/browser/extension.zip" download><Download size={18}/><span>Плагин Chrome</span></a><button className="sidebar-extension-download" title="Настройки подключения плагина" aria-label="Настройки подключения плагина" onClick={()=>setBrowserSettingsOpen(true)}><Settings size={17}/></button></div><button className="nav-item" onClick={()=>setUpdatesOpen(true)}><RefreshCw size={18}/>Обновления</button></div>
 </aside>
 {mobile&&<button className="mobile-backdrop" title="Закрыть меню" aria-label="Закрыть меню" onClick={()=>setMobile(false)}/>}
 <div className="main-wrap"><header className="topbar"><div className="breadcrumb"><button className="icon-button mobile-menu" title="Открыть меню" aria-label="Открыть меню" onClick={()=>setMobile(true)}><Menu size={20}/></button><button className="breadcrumb-link" onClick={()=>navigate('apps')}>{config.title||'NodeDeck'}</button><ChevronRight size={14}/><button className="breadcrumb-link current" onClick={()=>navigate(section)}>{({analytics:'Аналитика',browser:'Расширение Chrome',devices:'Устройства',network:'Обзор сети',favorites:'Избранное',settings:'Настройки',notes:'Заметки',keys:'Хранилище',about:'О проекте'})[section]||'Приложения'}</button></div><div className="top-actions"><span className="prototype-badge">{error?'Нет связи':'Подключено'}</span>{config.show_clock&&<time>{clock.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})}</time>}<button className="icon-button" title="Выйти" aria-label="Выйти" onClick={async()=>{try{await api('/auth/logout','POST');setAuth(false)}catch(e){setToast(e.message)}}}><ArrowRight size={18}/></button><button className="icon-button theme-top" title={dark?'Светлая тема':'Тёмная тема'} aria-label={dark?'Светлая тема':'Тёмная тема'} onClick={theme}>{dark?<Sun size={18}/>:<Moon size={18}/>}</button><button className="avatar small account-avatar" title="Личный аккаунт" aria-label="Личный аккаунт" onClick={()=>setAccountOpen(true)}>{auth.username?.slice(0,1).toUpperCase()}</button></div></header>
 <main>{section==='analytics'?<AnalyticsPage apps={apps} groups={manualGroups} renderApp={renderCard} onCredentials={setCredentialService} notify={setToast}/>:section==='browser'?<BrowserAccessPage apps={apps} groups={manualGroups} notify={setToast}/>:section==='devices'?<DevicesPage apps={apps} notify={setToast} onServices={(host,name)=>{navigate('apps');setDeviceFilter({host,name})}}/>:section==='settings'?<SettingsPage config={config} onOpenAccount={()=>setAccountOpen(true)} onRestored={async()=>{await Promise.allSettled(refreshInFlight.current.values());await refresh()}} onSaved={c=>{setConfig(c);setDark(c.theme!=='light')}} notify={setToast}/>:section==='keys'?<VaultPage onChanged={refresh} renderApp={renderCard} groups={manualGroups} apps={apps} notify={setToast}/>:section==='notes'?<NotesPage notify={setToast}/>:section==='about'?<section className="network-panel"><h1>{config.title}</h1><p>{config.about_project}</p><h2>{config.author_name}</h2><p>{config.author_bio}</p>{/^https?:\/\//.test(config.author_url)&&<a href={config.author_url} target="_blank" rel="noreferrer">Сайт автора →</a>}</section>:<>
 {config.show_stats&&<section className="network-summary" aria-label="Сводка сети"><div className="network-summary-title"><Radio size={18}/><strong>Домашняя сеть</strong><span>{config.scan_cidr_default||'Автоматически'}</span></div><div className="network-summary-counts"><span><b>{apps.length}</b> Сервисы</span><span><b>{hostCount}</b> IP-адреса</span></div></section>}
 {section==='network'?<section className="network-panel scan-panel"><div className="section-heading"><div><h2>Сканирование сети</h2></div><button className="icon-button" title="Основные настройки сканирования" aria-label="Основные настройки сканирования" onClick={()=>navigate('settings')}><Settings2 size={18}/></button></div><div className="scan-status"><div className="scan-progress"><span className={scanning?'rotating':''}><Radar size={32}/></span><div><strong>{scanning?scanView.label:scanFinished?'Проход завершён':latestJob?({'failed':'Ошибка сканирования',cancelled:'Сканирование остановлено',completed:'Проход завершён'})[latestJob.status]||latestJob.status:'Готовы исследовать сеть'}</strong><p>{latestJob?.cidr||quickScan.cidr||config.scan_cidr_default||'Выберите диапазон'}</p><div className="progress-track"><div style={{width:progress+'%'}}/></div></div><b>{scanView.percentLabel}</b><button className="secondary-button" disabled={busy} type={scanning?"button":"submit"} form={scanning?undefined:"quick-scan"} onClick={scanning?()=>startScan():undefined}>{scanning?<Pause size={16}/>:<Play size={16}/>} {busy?'Подождите…':scanning?'Остановить':'Запустить'}</button></div><ScanMetrics job={latestJob} view={scanView}/></div>{error&&<p role="alert" className="error-banner">Не удалось обновить часть данных: {error}</p>}{latestJob?.error_message&&<p className="error-banner">{latestJob.error_message}</p>}<details className="scan-options" key={scanning?'running':'idle'} open={!scanning}><summary>Параметры запуска</summary><QuickScan config={config} network={network} value={quickScan} onChange={setQuickScan} disabled={busy||scanning} onSubmit={startScan}/></details><div className="scan-history-section"><ScanHistory jobs={jobs} onRepeat={repeatScan} disabled={busy||scanning}/></div></section>:<>
 <section className="library card-display" {...cardDisplayProps(cardDisplay)}><div className="section-heading"><div className="heading-inline"><h2>{section==='favorites'?'Избранное':'Ваши приложения'}</h2><span className="count-badge">{filtered.length}</span></div><div className="library-actions"><button className="primary-button" onClick={()=>setTransferOpen(true)}><Plus size={16}/>Действия</button>{groupMode!=='tiles'&&<div className="view-switch" aria-label="Вид карточек"><button className={view==='grid'?'selected':''} title="Карточки" aria-label="Карточки" aria-pressed={view==='grid'} onClick={()=>setView('grid')}><Grid2X2 size={16}/></button><button className={view==='list'?'selected':''} title="Список" aria-label="Список" aria-pressed={view==='list'} onClick={()=>setView('list')}><List size={18}/></button></div>}<ViewSettings value={cardDisplay} onChange={setCardDisplay} view={groupMode==='tiles'?'grid':view}/></div></div>
 <div className="group-mode-toolbar"><div className="view-switch" aria-label="Представление групп"><button aria-pressed={groupMode==='ip'} className={groupMode==='ip'?'selected':''} onClick={()=>setGroupMode('ip')}>Авто по IP</button><button aria-pressed={groupMode==='manual'} className={groupMode==='manual'?'selected':''} onClick={()=>setGroupMode('manual')}>Мои группы</button><button aria-pressed={groupMode==='tiles'} className={groupMode==='tiles'?'selected':''} onClick={()=>{setGroupMode('tiles');setView('grid')}}>Только плитки</button></div>{groupMode==='manual'&&<button className="secondary-button" onClick={()=>setGroupEditor({})}><FolderOpen size={16}/>Управление группами</button>}</div><div className="toolbar"><label className="search"><Search size={18}/><AppInput ref={search} value={query} onChange={e=>setQuery(e.target.value)} placeholder="Название, IP-адрес или #номер…" aria-label="Поиск приложений"/>{query?<button className="icon-button" title="Очистить поиск" aria-label="Очистить поиск" onClick={()=>setQuery('')}><X size={14}/></button>:<kbd>Ctrl K</kbd>}</label></div><details className="library-filters"><summary><SlidersHorizontal size={16}/>Фильтры и сортировка{(protocol!=='all'||sort!=='manual')&&<span className="count-badge">{Number(protocol!=='all')+Number(sort!=='manual')}</span>}</summary><div className="filter-controls"><ProtocolFilter apps={apps} protocol={protocol} setProtocol={setProtocol}/><label>Сортировка<select aria-label="Сортировка" value={sort} onChange={e=>setSort(e.target.value)}><option value="manual">Вручную</option><option value="recommended">Рекомендуемые</option><option value="name">По названию</option><option value="host">По IP-адресу</option></select></label><button className="secondary-button" onClick={()=>{setDeviceFilter(null);setQuery('');setProtocol('all');setSort('manual')}}>Сбросить</button></div></details>

 {deviceFilter&&<div className="device-filter"><span>Устройство: {deviceFilter.name} · {deviceFilter.host}</span><button className="icon-button" title="Снять фильтр устройства" aria-label="Снять фильтр устройства" onClick={()=>setDeviceFilter(null)}><X size={14}/></button></div>}
 {!loaded?<div className="empty"><Radar size={30}/><h3>Загружаем ваше пространство…</h3></div>:error?<div className="empty"><Globe size={30}/><h3>Не удалось обновить приложения</h3><p>{error}</p></div>:filtered.length===0&&!(!filtering&&groupMode==='manual')?<div className="empty"><Search size={30}/><h3>{section==='favorites'&&!query?'Здесь будет самое нужное':'Ничего не нашлось'}</h3><button className="secondary-button" onClick={()=>{navigate('apps')}}>Все приложения <ArrowRight size={15}/></button></div>:groupMode==='tiles'?<div className="app-grid">{filtered.map(renderCard)}</div>:<GroupBoard sort={sort} onSort={setSort} filtering={filtering} allApps={apps} onHealthCheck={checkAvailability} mode={groupMode} onSaved={refresh} apps={filtered} groups={manualGroups} hostName={hostName} isCollapsed={isHostCollapsed} toggle={toggleHost} collapseAll={(keys,closed)=>(filtering?setSearchCollapsedHosts:setCollapsedHosts)(items=>closed?[...new Set([...items,...keys])]:items.filter(key=>!keys.includes(key)))} view={view} onRename={host=>setHostEditor({host,name:hostNames.find(h=>h.host===host)?.name||''})} onGroup={setGroupEditor} onScan={setScanHost} scanning={scanning} renderCard={renderCard}/>}
 </section></>}
 </>}
 {error&&<footer><span>Нет связи с сервером</span></footer>}
 </main></div>
 {detail&&<ServiceDetail key={detail.id} app={apps.find(a=>a.id===detail.id)||detail} apps={apps} groups={manualGroups} vaultEnabled={!!config?.show_vault} onClose={()=>setDetail(null)} onChanged={refresh} notify={setToast} toggleFavorite={toggleFavorite} checkAvailability={checkAvailability} scanning={scanning} onEdit={()=>{setEditor(apps.find(a=>a.id===detail.id)||detail);setDetail(null)}} onMove={()=>{setMoveService(detail);setDetail(null)}} onScan={()=>{setScanHost(detail.host);setDetail(null)}}/>}
 {settings&&<dialog ref={dialog} aria-label="Настройки" onCancel={closeModal}><div className="dialog-content"><button className="icon-button close-dialog" aria-label="Закрыть" onClick={closeModal}><X size={20}/></button><div className="eyebrow">ВАШЕ ПРОСТРАНСТВО</div><h2>Настройте под себя</h2><p>Визуальные настройки сохраняются в этом браузере.</p><div className="setting-row"><span>Оформление</span><button className="secondary-button" onClick={theme}>{dark?<Moon size={16}/>:<Sun size={16}/>} {dark?'Тёмное':'Светлое'}</button></div><div className="setting-row"><span>Вид приложений</span><button className="secondary-button" onClick={()=>setView(view==='grid'?'list':'grid')}>{view==='grid'?'Карточки':'Список'}</button></div><div className="design-palette"><span/><span/><span/><span/><span/></div><p className="demo-note">Manrope · Lucide · Motion<br/>Единая шкала отступов, скруглений и цветов.</p></div></dialog>}
 {moveService&&<MoveService service={moveService} groups={manualGroups} apps={apps} hostName={hostName} onClose={()=>setMoveService(null)} onSaved={refresh}/>}
 {scanHost&&<HostScan host={scanHost} fullScan={config.full_scan_default} onClose={()=>setScanHost(null)} onStarted={async()=>{await refresh();setToast("Сканирование запущено")}}/>}
 {hostEditor&&<HostNameEditor value={hostEditor} onClose={()=>setHostEditor(null)} onSaved={refresh}/>}
 {groupEditor&&<ServiceGroups initial={groupEditor} apps={apps} groups={manualGroups} onClose={()=>setGroupEditor(false)} onSaved={refresh} notify={setToast}/>}
 {browserSettingsOpen&&<Modal className="browser-settings-dialog" onClose={()=>setBrowserSettingsOpen(false)}><BrowserAccessPage apps={apps} groups={manualGroups} notify={setToast} onClose={()=>setBrowserSettingsOpen(false)}/></Modal>}
 {accountOpen&&<AccountModal username={auth.username} onClose={()=>setAccountOpen(false)} onLogout={()=>{setAccountOpen(false);setAuth(false)}}/>}
 {updatesOpen&&<UpdateModal onClose={()=>setUpdatesOpen(false)}/>}
 {transferOpen&&<TransferModal onAdd={()=>{setTransferOpen(false);setEditor({name:'',url:''})}} onClose={()=>setTransferOpen(false)} onSaved={refresh} notify={setToast}/>}
{credentialService&&<Modal onClose={()=>setCredentialService(null)}><VaultPage onChanged={refresh} renderApp={renderCard} groups={manualGroups} apps={apps} service={credentialService} notify={setToast} onClose={()=>setCredentialService(null)}/></Modal>}
{editor&&<ServiceEditor service={editor} onClose={()=>setEditor(null)} onSaved={async()=>{setEditor(null);await refresh()}} notify={setToast}/>}
 <AnimatePresence>{toast&&<motion.div role="status" className="toast" initial={{y:20,opacity:0}} animate={{y:0,opacity:1}} exit={{opacity:0}}><Check size={17}/>{toast}</motion.div>}</AnimatePresence>
 </div></MotionConfig>
}
function NetworkGraphic(){return <div className="network-graphic" aria-hidden="true"><svg className="connections" viewBox="0 0 440 220"><defs><linearGradient id="line"><stop stopColor="#b6a1fa"/><stop offset="1" stopColor="#e2def3"/></linearGradient></defs><ellipse cx="235" cy="110" rx="154" ry="88"/><ellipse cx="235" cy="110" rx="105" ry="60"/><path d="M85 48 L233 112 L365 45 M233 112 L380 167 M233 112 L118 180"/><circle r="3" fill="#8c6ae8"><animateMotion dur="5s" repeatCount="indefinite" path="M85 48 L233 112 L365 45"/></circle><circle r="3" fill="#8c6ae8"><animateMotion dur="6s" repeatCount="indefinite" path="M380 167 L233 112 L118 180"/></circle></svg><div className="network-node node-a"><FolderOpen size={21}/></div><div className="network-node node-b"><Code2 size={22}/></div><div className="network-node node-c"><Bot size={22}/></div><div className="network-node node-d"><Activity size={22}/></div><div className="network-hub"><Layers size={32}/><span className="hub-dot"/></div><span className="network-caption">ВСЁ ПОД РУКОЙ.</span></div>}


createRoot(document.getElementById('root')).render(<><PortalResult/><App/></>);
