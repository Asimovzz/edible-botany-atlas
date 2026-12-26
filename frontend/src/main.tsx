import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Atlas, Compare, Detail, Hero, emptyFilters } from './Atlas';
import { Capture } from './Capture';
import { DeleteObservationDialog, Gallery, Notebook, RecordView, SharedRecord } from './Notebook';
import { api, messageOf } from './model';
import type { Observation, Personal, Plant } from './model';
import { Empty, Icon } from './ui';
import './style.css';
import './mobile.css';
import './holiday.css';

const getRoute=()=>window.location.hash.replace(/^#\/?/,'').split('/');
function App() {
  const [route,setRoute]=useState(getRoute);
  const [page,id,other]=route;
  const [filters,setFilters]=useState(emptyFilters);
  const origin=useRef<{hash:string;scroll:number;chips:number}|null>(null);
  const [plants,setPlants]=useState<Plant[]|null>(null);
  const [me,setMe]=useState<Personal>({favorites:[],observations:[]});
  const [deleteTarget,setDeleteTarget]=useState<Observation|null>(null);
  const [error,setError]=useState('');
  const [reload,setReload]=useState(0);
  const [toast,setToast]=useState('');
  const toastTime=useRef<number|undefined>(undefined);
  const dismissOnNavigation=useRef(false);
  const busyFavorites=useRef(new Set<string>());
  const notify=useCallback((message:string, local=false)=>{
    window.clearTimeout(toastTime.current);
    dismissOnNavigation.current=local;
    setToast(message);
    toastTime.current=window.setTimeout(()=>setToast(''),local?2200:4500);
  },[]);
  useEffect(()=>{
    const scrollMode=history.scrollRestoration;
    history.scrollRestoration='manual';
    function onHash(event:HashChangeEvent) {
      setDeleteTarget(null);
      if(dismissOnNavigation.current)setToast('');
      const next=getRoute();
      const atlas=document.getElementById('atlas');
      const previous=new URL(event.oldURL).hash||'#/';
      if(next[0]==='plant'||next[0]==='compare'){
        if(atlas || previous==='#/notebook/favorites'){
          origin.current={hash:previous,scroll:window.scrollY,chips:atlas?.querySelector('.filters')?.scrollLeft??0};
        }
      }
      setRoute(next);
    }
    window.addEventListener('hashchange',onHash);
    return ()=>{window.removeEventListener('hashchange',onHash);history.scrollRestoration=scrollMode;};
  },[]);
  useLayoutEffect(()=>{
    const from=origin.current;
    if(from && from.hash===(window.location.hash||'#/')){
      window.scrollTo(0,from.scroll);
      document.querySelector('#atlas .filters')?.scrollTo(from.chips,0);
    }else window.scrollTo(0,0);
    if(route[0]!=='plant'&&route[0]!=='compare')origin.current=null;
  },[route]);
  useEffect(()=>{
    let live=true;setError('');
    Promise.all([api<Plant[]>('/api/plants'),api<Personal>('/api/me')]).then(([cards,personal])=>{if(live){setPlants(cards);setMe(personal);}}).catch(e=>{if(live)setError(messageOf(e));});
    return ()=>{live=false;};
  },[reload]);
  useEffect(()=>{
    const title=page==='plant'?plants?.find(p=>p.id===id)?.name:({atlas:'食用植物图鉴',notebook:'我的标本册',gallery:'班级展厅',capture:'拍照识物',compare:'植物双卡对照',shared:'分享的标本',observation:'我的观察'} as Record<string,string>)[page];
    document.title=(title?title+' · ':'')+'食植图鉴';
  },[page,id,plants]);
  async function favorite(slug:string) {
    if(busyFavorites.current.has(slug))return;
    busyFavorites.current.add(slug);
    const already=me.favorites.includes(slug);
    try {await api('/api/favorites/'+encodeURIComponent(slug),{method:already?'DELETE':'PUT'});
      setMe(prev=>({...prev,favorites:already?prev.favorites.filter(id=>id!==slug):Array.from(new Set([...prev.favorites,slug]))}));
      notify(already?'已取消收藏':'已收藏到我的标本册',true);
    }catch(e){notify(messageOf(e));}finally{busyFavorites.current.delete(slug);}
  }
  function replaceObservation(record:Observation) {
    setMe(prev=>({...prev,observations:[record,...prev.observations.filter(r=>r.id!==record.id)]}));
  }
  function removeObservation(deletedId: string) {
    setDeleteTarget(null);
    setMe(prev=>({...prev,observations:prev.observations.filter(o=>o.id!==deletedId)}));
    const [current, currentId] = getRoute();
    if (current === 'observation' && currentId === deletedId) {
      window.location.replace('#/notebook');
    }
    notify('标本已删除');
  }
  const shared={plants:plants??[],favorites:me.favorites,save:favorite};
  const home=!page||page==='atlas';
  let screen;
  if(error)screen=<Empty title="暂时无法载入图鉴"><p>{error}</p><button className="btn outline" onClick={()=>setReload(n=>n+1)}>重新连接</button></Empty>;
  else if(!plants)screen=<div role="status" className="loading"><Icon name="sprout"/>正在翻开植物图鉴…</div>;
  else if(home)screen=<>{!page&&<Hero/>}<Atlas {...shared} filters={filters} setFilters={setFilters}/></>;
  else if(page==='plant'){
    const plant=plants.find(p=>p.id===id);if(plant)screen=<Detail {...shared} plant={plant} back={origin.current?.hash}/>;
  } else if(page==='compare') screen=<Compare key={route.join('/')} plants={plants} first={id} second={other} back={origin.current?.hash}/>;
  else if(page==='capture') screen=<Capture plants={plants} manualOnly={me.manual_only} onSaved={r=>{replaceObservation(r);notify('观察已存入标本册');}}/>;
  else if(page==='notebook')screen=<Notebook {...shared} tab={id} observations={me.observations} onDelete={setDeleteTarget}/>;
  else if(page==='gallery')screen=<Gallery/>;
  else if(page==='shared'&&id)screen=<SharedRecord key={id} plants={plants} id={id} notify={notify}/>;
  else if(page==='observation'){
    const obs=me.observations.find(o=>o.id===id);
    if(obs)screen=<RecordView key={id} obs={obs} plants={plants} owner replace={replaceObservation} notify={notify} onDelete={setDeleteTarget}/>;
  }
  if(!screen)screen=<Empty title="没有找到这份记录"><a href="#/" className="btn primary">回到首页</a></Empty>;
  const nav=[
    {text:'植物图鉴',short:'图鉴',path:'/',icon:'book',active:home||page==='plant'||page==='compare'},
    {text:'拍照识物',short:'识物',path:'/capture',icon:'camera',active:page==='capture'},
    {text:'我的标本册',short:'标本册',path:'/notebook',icon:'bookmark',active:page==='notebook'||page==='observation'},
    {text:'班级展厅',short:'展厅',path:'/gallery',icon:'gallery',active:page==='gallery'||page==='shared'}
  ] as const;
  const showBrand=home||page==='notebook'||page==='gallery';
  return <><a className="skip" href="#content" onClick={e=>{e.preventDefault();document.getElementById('content')?.focus();}}>跳到正文</a>
    <header className={showBrand?'top':'top secondary'}><div className="top-inner"><a className="brand" href="#/" aria-label="食植图鉴首页"><span className="brand-mark"><Icon name="logo" size={28}/></span>食植图鉴</a>
      <nav aria-label="主导航">{nav.filter(n=>n.path!=='/capture').map(n=><a key={n.path} className={n.active?'current':''} href={'#'+n.path} aria-current={n.active?'page':undefined}><Icon name={n.icon} size={16}/>{n.text}</a>)}</nav>
      {home&&<a className="favorites-link" href="#/notebook/favorites"><Icon name="bookmark" size={18}/>我的收藏</a>}
      <a className="header-capture" href="#/capture" aria-current={page==='capture'?'page':undefined}><Icon name="camera" size={17}/>拍照识物</a></div></header>
    <main className={'container'+(home?' home':'')} id="content" tabIndex={-1}>{screen}</main>
    <nav className="mobile-nav" aria-label="主导航">{nav.map(n=>
      <a key={n.path} href={'#'+n.path} aria-current={n.active?'page':undefined}
         onClick={()=>{if(window.location.hash==='#'+n.path)window.scrollTo(0,0);}}>
        <Icon name={n.icon} size={23}/>{n.short}
      </a>)}</nav>
    {deleteTarget&&<DeleteObservationDialog obs={deleteTarget} onCancel={()=>setDeleteTarget(null)} onDeleted={removeObservation}/>}
    <footer><span><Icon name="logo" size={20}/>食植图鉴</span><p>舌尖上的植物学 · 课程作品</p></footer>
    {toast&&<div className="toast" role="status">{toast}<button aria-label="关闭提示" onClick={()=>setToast('')}><Icon name="close" size={15}/></button></div>}
  </>;
}
createRoot(document.getElementById('root')!).render(<App/>);
