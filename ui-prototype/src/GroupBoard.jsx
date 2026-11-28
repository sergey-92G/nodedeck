import {groupCardIndex} from './collectionIndexes.mjs';
import {AppInput} from './FormFields';
import React,{useEffect,useRef,useState,useMemo} from 'react';
import {DndContext,PointerSensor,KeyboardSensor,useSensor,useSensors,useDraggable,useDroppable,DragOverlay,pointerWithin} from '@dnd-kit/core';
import {Server,FolderOpen,ChevronRight,ChevronDown,Settings2,Radar,GripVertical,FolderPlus,Activity,ArrowDownWideNarrow} from 'lucide-react';
import {api} from './api';
import {partitionCards} from './groupSorting.mjs';
import {AvailabilityLed,groupAvailability} from './Availability';

// Сервер проверяет циклы при переносе групп.
function acceptsDrag(active,target){
 const data=active?.data.current;
 if(data?.kind!=='group')return target.data.current?.kind!=='group-root';
 if(target.data.current?.kind==='group-root')return data.parentId!=null;
 return target.data.current?.kind==='group-target'&&target.data.current.groupId!==null&&target.data.current.groupId!==data.groupId&&target.data.current.groupId!==data.parentId;
}
function RootGroupTarget(){
 const {setNodeRef,isOver}=useDroppable({id:'group-root',data:{kind:'group-root'}});
 return <div ref={setNodeRef} className={`group-root-target ${isOver?'drop-target':''}`}><FolderOpen size={18}/>Верхний уровень</div>;
}
// Перенос с клавиатуры доступен также для свёрнутых групп.
function groupCoordinates(event,{context,currentCoordinates}){
 const direction={ArrowDown:1,ArrowRight:1,ArrowUp:-1,ArrowLeft:-1}[event.code];
 if(!direction)return;
 event.preventDefault();
 const {droppableContainers,droppableRects,collisionRect,over,active}=context;
 const targets=droppableContainers.getEnabled().filter(target=>acceptsDrag(active,target)).sort((a,b)=>(droppableRects.get(a.id)?.top??0)-(droppableRects.get(b.id)?.top??0));
 if(!targets.length||!collisionRect)return currentCoordinates;
 const index=targets.findIndex(t=>t.id===(over?.id??active?.data.current?.groupKey));
 const target=targets[Math.max(0,Math.min(targets.length-1,index+direction))];
 const rect=droppableRects.get(target.id);
 if(!rect)return currentCoordinates;
 return {x:currentCoordinates.x+rect.left+rect.width/2-collisionRect.left-collisionRect.width/2,y:currentCoordinates.y+rect.top+30-collisionRect.top-collisionRect.height/2};
}
function DraggableCard({app,index,renderCard,disabled,groupKey,selecting,selected,onSelect}){
 const {setNodeRef:setDropRef,isOver}=useDroppable({id:`card:${app.id}`,disabled,data:{groupKey,cardId:app.id,depth:10}});
 const {attributes,listeners,setNodeRef,setActivatorNodeRef,isDragging}=useDraggable({id:app.id,disabled,data:{groupKey}});
 return <div ref={node=>{setNodeRef(node);setDropRef(node)}} className={`draggable-card ${isOver?'card-drop-target':''} ${isDragging?'dragging':''} ${selecting?'selectable-card':''} ${selected?'selected-card':''}`} onClick={e=>{if(selecting&&!e.target.closest('button,a,input,label,summary,select,textarea'))onSelect(app.id)}}>{selecting?<label className="card-select"><AppInput type="checkbox" aria-label={`Выбрать ${app.name} ${app.host}:${app.port}`} checked={selected} onChange={()=>onSelect(app.id)}/></label>:<button ref={setActivatorNodeRef} className="drag-handle icon-button" {...attributes} {...listeners} title={`Перетащить ${app.name}`} aria-label={`Перетащить ${app.name}`} disabled={disabled}><GripVertical size={18}/></button>}{renderCard(app,index)}</div>;
}
function GroupSection({item,manual,collapsed,toggle,view,onRename,onGroup,onScan,scanning,renderCard,busy,selection,onStart,onSelect,onCancel,onCreate,onSelectAll,selectionGroup,renderNested,onHealthCheck,groupSort,onGroupSort}){
 const {setNodeRef,isOver}=useDroppable({id:item.key,disabled:!manual||busy||!!selection,data:{kind:'group-target',groupId:item.id,parentId:item.group?.parent_id,depth:item.depth||0}});
 const {setNodeRef:setDragRef,setActivatorNodeRef,attributes,listeners,isDragging}=useDraggable({id:`group:${item.key}`,disabled:!manual||item.id===null||busy||!!selection,data:{kind:'group',groupId:item.id,parentId:item.group?.parent_id,hasChildren:item.hasChildren}});
 return <section ref={node=>{setNodeRef(node);setDragRef(node)}} className={`server-group ${collapsed?'is-collapsed':'is-expanded'} ${isDragging?'dragging':''} ${isOver?'drop-target':''} ${item.group?.parent_id?'subgroup':''}`} data-group={item.key} aria-label={`Группа ${item.name}`}><header className="server-group-header"><button className="host-group-toggle" aria-expanded={!collapsed} aria-controls={`body-${item.key}`} onClick={()=>toggle(item.key)}>{collapsed?<ChevronRight size={18}/>:<ChevronDown size={18}/>}<span className="server-symbol">{manual?<FolderOpen size={20}/>:<Server size={20}/>}</span><span className="group-name"><strong>{item.name}</strong>{!manual&&item.name!==item.host&&<small>{item.host}</small>}</span><span className="count-badge">{item.cards.length+(item.children||[]).reduce(function count(n,g){return n+g.cards.length+(g.children||[]).reduce(count,0)},0)}{item.filtering&&` из ${item.healthCards.length}`}</span></button><div className="group-tools"><div className="group-tool-cluster"><AvailabilityLed value={groupAvailability(item.healthCards)} label={item.name}/><button className="icon-button" title={`Проверить доступность группы ${item.name}`} aria-label={`Проверить доступность группы ${item.name}`} disabled={!item.healthCards.length||item.healthCards.some(a=>a.availability?.checking)} onClick={()=>onHealthCheck(item.healthCards.map(a=>a.id))}><Activity size={17}/></button></div><div className="group-tool-cluster">{manual?<>{item.cards.length>0&&!selection&&<button className="icon-button" title={item.id===null?'Создать группу из выбранных':`Создать подгруппу в ${item.name}`} aria-label={item.id===null?'Создать группу из выбранных':`Создать подгруппу в ${item.name}`} disabled={busy} onClick={()=>onStart(item)}><FolderPlus size={18}/></button>}{item.id!==null&&<button ref={setActivatorNodeRef} className="drag-handle group-drag-handle icon-button" {...attributes} {...listeners} disabled={busy||!!selection} title={`Перетащить группу «${item.name}»`} aria-label={`Перетащить группу «${item.name}»`}><GripVertical size={18}/></button>}{item.id!==null&&<button className="icon-button" title={`Изменить группу ${item.name}`} aria-label={`Изменить группу ${item.name}`} onClick={()=>onGroup({group:item.group})}><Settings2 size={17}/></button>}</>:<><button className="icon-button" title={`Сканировать группу ${item.host}`} aria-label={`Сканировать группу ${item.host}`} disabled={scanning} onClick={()=>onScan(item.host)}><Radar size={17}/></button><button className="icon-button" title={`Название группы ${item.host}`} aria-label={`Название группы ${item.host}`} onClick={()=>onRename(item.host)}><Settings2 size={17}/></button></>}<label className={`group-sort-control ${groupSort!=='default'?'is-active':''}`} title={`Сортировка: ${{default:'Общая',manual:'Ручная',port:'По порту',protocol:'По протоколу'}[groupSort]}`}><ArrowDownWideNarrow size={17} aria-hidden="true"/><select aria-label={`Сортировка группы ${item.name}`} value={groupSort} disabled={busy||!!selection} onChange={e=>onGroupSort(item.key,e.target.value)}><option value="default">Общая</option><option value="manual">Ручная</option><option value="port">По порту</option><option value="protocol">По протоколу</option></select></label></div></div></header>{!collapsed&&<div className="server-group-body" id={`body-${item.key}`}>{selection&&item.id===selectionGroup&&<div className="selection-toolbar"><span role="status">Выбрано: {selection.length}</span><button className="subtle-button" onClick={onSelectAll}>Выбрать все</button><button className="primary-button" disabled={!selection.length||busy} onClick={onCreate}>{item.id===null?'Создать группу':'Создать подгруппу'}</button><button className="subtle-button" disabled={busy} onClick={onCancel}>Отмена</button></div>}{partitionCards(item.cards,groupSort).map(section=><div className="group-sort-section" key={section.key}>{section.label&&<div className="group-sort-divider"><span>{section.label}</span><span className="count-badge">{section.cards.length}</span></div>}<div className={`app-grid ${view==='list'?'list-view':''}`}>{section.cards.map((a,i)=><DraggableCard key={a.id} groupKey={item.key} app={a} index={i} renderCard={renderCard} disabled={busy||!!selection} selecting={!!selection&&item.id===selectionGroup} selected={selection?.includes(a.id)||false} onSelect={onSelect}/>)}</div></div>)}{item.children?.length>0&&<div className="group-collection">{item.children.map(renderNested)}</div>}{!item.cards.length&&!item.children?.length&&<div className="group-empty">Нет приложений</div>}</div>}</section>;
}
export function GroupBoard({sort,filtering=false,apps,allApps=apps,onHealthCheck,groups,mode,hostName,isCollapsed,toggle,collapseAll,view,onRename,onGroup,onScan,scanning,renderCard,onSaved}){
 const manual=mode==='manual',[active,setActive]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),locked=useRef(false);

 const [groupSorts,setGroupSorts]=useState(()=>{try{const value=JSON.parse(localStorage.getItem('nd-group-sorting'));return value&&typeof value==='object'&&!Array.isArray(value)?value:{}}catch{return {}}});
 function setGroupSort(key,value){setGroupSorts(current=>{const next={...current,[key]:value};try{localStorage.setItem('nd-group-sorting',JSON.stringify(next))}catch{}return next})}

 const [orders,setOrders]=useState({}),[orderReady,setOrderReady]=useState(false);
 useEffect(()=>{api('/service-groups/layout/order').then(data=>{setOrders(data);setOrderReady(true)}).catch(e=>setError(e.message))},[]);
 const [selection,setSelection]=useState(null),[creating,setCreating]=useState(false),[selectionGroup,setSelectionGroup]=useState(null);
 useEffect(()=>{setSelection(null);setCreating(false)},[mode]);
 const sensors=useSensors(useSensor(PointerSensor,{activationConstraint:{distance:6}}),useSensor(KeyboardSensor,{coordinateGetter:groupCoordinates}));
 const cardIndex=useMemo(()=>groupCardIndex(apps,groups),[apps,groups]);
 const flatItems=useMemo(()=>{
 const items=manual?[...groups.map(g=>({key:`manual:${g.id}`,id:g.id,name:g.name,group:g,cards:[...cardIndex.byGroup.get(g.id)]})),{key:'manual:none',id:null,name:'Без группы',cards:[...cardIndex.ungrouped]}]:[...cardIndex.byHost.keys()].sort((a,b)=>a.localeCompare(b,'ru',{numeric:true})).map(host=>({key:`ip:${host}`,host,name:hostName(host),cards:[...cardIndex.byHost.get(host)]}));
 for(const item of items){if((groupSorts[item.key]||'default')==='manual'||((groupSorts[item.key]||'default')==='default'&&sort==='manual')){const order=orders[item.key]||[];const rank=new Map(order.map((id,i)=>[id,i]));item.cards.sort((a,b)=>(rank.get(a.id)??Infinity)-(rank.get(b.id)??Infinity))}}
 return items;
 },[manual,groups,cardIndex,hostName,groupSorts,sort,orders]);
 const nest=(item,depth=0)=>({...item,depth,children:item.id===null?[]:flatItems.filter(g=>g.group?.parent_id===item.id).map(child=>nest(child,depth+1))});
 const tree=manual?flatItems.filter(g=>!g.group?.parent_id).map(item=>nest(item)):flatItems;
 const prune=items=>items.map(item=>({...item,children:prune(item.children||[])})).filter(item=>item.cards.length||item.children.length);
 const items=filtering?prune(tree):tree;
 const flatten=nodes=>nodes.flatMap(item=>[item,...flatten(item.children||[])]);
 const visibleItems=flatten(items);
 const keys=visibleItems.map(g=>g.key),allClosed=keys.length>0&&keys.every(isCollapsed);
 const visibleUngrouped=flatItems.find(g=>g.id===selectionGroup)?.cards||[];
 const selected=selection;
 const onSelect=id=>setSelection(ids=>ids.includes(id)?ids.filter(x=>x!==id):[...ids,id]);
 function onStart(item){setSelectionGroup(item.id);setSelection([]);setError('');if(isCollapsed(item.key))toggle(item.key)}
 async function drop({active,over}){
  setActive(null);if(!over||locked.current||selection)return;
  if(!orderReady)return;
  if(active.data.current?.kind==='group'){
   if(!manual||!acceptsDrag(active,over))return;
   const group=groups.find(g=>g.id===active.data.current.groupId);
   if(!group)return;
   const parentId=over.id==='group-root'?null:over.data.current.groupId;
   locked.current=true;setBusy(true);setError('');
   try{await api(`/service-groups/${group.id}`,'PUT',{name:group.name,service_ids:group.service_ids,parent_id:parentId});await onSaved()}
   catch(e){setError(e.message)}finally{locked.current=false;setBusy(false)}
   return;
  }
  const source=flatItems.find(g=>g.key===active.data.current?.groupKey);
  const destination=flatItems.find(g=>g.key===(over.data.current?.groupKey||over.id));
  if(!source||!destination)return;
  if(source.key!==destination.key&&!manual)return;
  const cardId=over.data.current?.cardId;
  if(source.key===destination.key&&(!cardId||cardId===active.id))return;
  locked.current=true;setBusy(true);setError('');
  try{
   if(source.key!==destination.key)await api(`/service-groups/members/${active.id}`,'PUT',{group_id:destination.id});
   const ids=destination.cards.map(a=>a.id),from=ids.indexOf(active.id),to=ids.indexOf(cardId);
   if(from>=0)ids.splice(from,1);
   ids.splice(to<0?ids.length:to,0,active.id);
   const order=await api('/service-groups/layout/order','PUT',{scope:destination.key,service_ids:ids});
   setOrders(current=>({...current,[destination.key]:order}));if(source.key===destination.key)setGroupSort(destination.key,'manual');else if(!['port','protocol'].includes(groupSorts[destination.key]))setGroupSort(destination.key,'manual');await onSaved();
  }catch(e){setError(e.message);await onSaved()}finally{locked.current=false;setBusy(false)}
 }
 function renderSection(item){
  const memberIds=manual?new Set([...(item.group?.service_ids||[]),...flatten(item.children||[]).flatMap(g=>g.group?.service_ids||[])]):null;
  item={...item,hasChildren:manual&&groups.some(g=>g.parent_id===item.id),filtering,healthCards:allApps.filter(a=>manual?(item.id===null?!groups.some(g=>g.service_ids.includes(a.id)):memberIds.has(a.id)):a.host===item.host)};
  return <GroupSection key={item.key} {...{item,manual,toggle,view,onRename,onGroup,onScan,scanning,renderCard,busy:busy||!orderReady,onStart,onSelect,selectionGroup,onHealthCheck}} groupSort={groupSorts[item.key]||'default'} onGroupSort={setGroupSort} renderNested={renderSection} selection={selected} onCancel={()=>setSelection(null)} onCreate={()=>setCreating(true)} onSelectAll={()=>setSelection(ids=>[...new Set([...ids,...visibleUngrouped.map(a=>a.id)])])} collapsed={isCollapsed(item.key)}/>}
 return <DndContext sensors={sensors} collisionDetection={args=>pointerWithin({...args,droppableContainers:args.droppableContainers.filter(target=>acceptsDrag(args.active,target)),pointerCoordinates:args.pointerCoordinates||{x:args.collisionRect.left+args.collisionRect.width/2,y:args.collisionRect.top+args.collisionRect.height/2}}).sort((a,b)=>(args.droppableContainers.find(c=>c.id===b.id)?.data.current?.depth||0)-(args.droppableContainers.find(c=>c.id===a.id)?.data.current?.depth||0))} onDragStart={({active})=>{setActive(active.data.current?.kind==='group'?{...groups.find(g=>g.id===active.data.current.groupId),kind:'group'}:apps.find(a=>a.id===active.id));setError('')}} onDragCancel={()=>setActive(null)} onDragEnd={drop} accessibility={{screenReaderInstructions:{draggable:'Нажмите пробел для переноса, стрелки для выбора карточки или группы, пробел для завершения, Escape для отмены.'},announcements:{onDragStart:({active})=>active.data.current?.kind==='group'?'Перенос группы начат':'Перенос приложения начат',onDragOver:({over})=>over?`Цель ${over.id==='group-root'?'Верхний уровень':apps.find(a=>a.id===over.data.current?.cardId)?.name||flatItems.find(g=>g.key===over.id)?.name||"группа"}`:'Вне группы',onDragEnd:()=> 'Перенос завершён',onDragCancel:()=> 'Перенос отменён'}}}><div className="group-board" aria-busy={busy}>{error&&<div className="error-banner" role="alert">{error}</div>}<div className="board-actions"><span>{busy?'Сохранение…':`Группы · ${items.length}`}</span><button className="subtle-button" onClick={()=>collapseAll(keys,!allClosed)}>{allClosed?'Развернуть всё':'Свернуть всё'}</button></div>{active?.kind==='group'&&<RootGroupTarget/>}<div className="group-collection">{items.map(renderSection)}</div></div><DragOverlay>{active&&<div className="drag-preview">{active.name}<small>{active.kind==='group'?'Группа':`${active.host}:${active.port}`}</small></div>}</DragOverlay>{creating&&<QuickGroup parentId={selectionGroup} selected={selected||[]} onClose={()=>setCreating(false)} onCreated={async()=>{setCreating(false);setSelection(null);await onSaved()}}/>}</DndContext>;
}

function QuickGroup({parentId,selected,onClose,onCreated}){
 const dialog=useRef(null),locked=useRef(false);
 const [name,setName]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{const prior=document.activeElement;dialog.current.showModal();return()=>prior?.focus()},[]);
 async function save(e){
  e.preventDefault();if(locked.current||!selected.length||!name.trim())return;
  locked.current=true;setBusy(true);setError('');
  try{await api('/service-groups','POST',{name:name.trim(),service_ids:selected,parent_id:parentId,ungrouped_only:parentId===null,from_parent_only:parentId!==null})}catch(e){setError(e.message);locked.current=false;setBusy(false);return}
  await onCreated();
 }
 return <dialog ref={dialog} className="editor-dialog quick-group-dialog" aria-label={parentId===null?'Создать группу':'Создать подгруппу'} onCancel={e=>{e.preventDefault();if(!busy)onClose()}}><form autoComplete="off" className="dialog-content" onSubmit={save}><h2>{parentId===null?'Создать группу':'Создать подгруппу'}</h2><span>Выбрано: {selected.length}</span><label className="config-field"><span>Название группы</span><AppInput autoFocus required maxLength={64} disabled={busy} value={name} onChange={e=>setName(e.target.value)}/></label>{error&&<p className="error-banner" role="alert">{error}</p>}<div className="dialog-actions"><button className="primary-button" disabled={busy||!selected.length||!name.trim()}>{busy?'Создание…':'Создать'}</button><button type="button" className="secondary-button" disabled={busy} onClick={onClose}>Отмена</button></div></form></dialog>
}
