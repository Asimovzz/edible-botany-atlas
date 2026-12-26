import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { CollectionProps } from './Atlas';
import { api,dateText,go,jsonRequest,messageOf } from './model';
import type { Plant,Observation } from './model';
import { Back,Empty,Icon,PlantCard } from './ui';
import './notebook-mobile.css';

function ObservationCard({obs,publicView=false}:{obs:Observation;publicView?:boolean}) {
  return <a className="obs-card" href={'#/'+(publicView?'shared/':'observation/')+obs.id}>
    <img loading="lazy" src={obs.photo_url} alt=""/>
    <div>
      <span className="plant-meta">
        <time dateTime={obs.created_at}>{dateText(obs.created_at)}</time>
        {!publicView && <span className={obs.shared?'shared':''}>{obs.shared?'已分享':'仅自己可见'}</span>}
      </span>
      <h3>{obs.name}</h3>
      {obs.note && <p>{obs.note}</p>}
    </div>
  </a>;
}
type RequestDeletion = (obs: Observation) => void;

export function DeleteObservationDialog({obs,onCancel,onDeleted}:{
  obs: Observation; onCancel: () => void; onDeleted: (id: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  async function confirmDeletion() {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api<void>('/api/observations/' + encodeURIComponent(obs.id), {method:'DELETE'});
      onDeleted(obs.id);
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  }

  return <dialog ref={dialog} className="delete-dialog" aria-labelledby="delete-title"
    aria-describedby="delete-description" onCancel={e => {e.preventDefault();if (!busy) onCancel();}}>
    <div className="delete-target">
      <img src={obs.photo_url} alt=""/>
      <div><h2 id="delete-title">删除这份标本？</h2>
        <p>{obs.name} · {dateText(obs.created_at)}</p></div>
    </div>
    <p id="delete-description">删除后，照片、笔记和修改记录都无法恢复。{obs.shared && '标本会从班级展厅移除，分享链接也会失效。'}</p>
    {error && <p className="alert" role="alert">{error}</p>}
    <div className="btns">
      <button type="button" className="btn outline" disabled={busy} onClick={onCancel}>取消</button>
      <button type="button" className="btn confirm-delete" disabled={busy} onClick={confirmDeletion}>
        {busy ? '正在删除…' : '确认删除'}
      </button>
    </div>
  </dialog>;
}

export function Notebook({observations,plants,favorites,save,onDelete,tab}:CollectionProps&{
  observations:Observation[];onDelete:RequestDeletion;tab?:string;
}) {
  const isFavorites=tab==='favorites';
  return <div className={isFavorites?'collection-page favorites-page':'collection-page notebook-page'}>
    <header className="page-title">
      <h1>我的标本册</h1>
      <p><span>翻阅亲手记录的植物，重读收藏的知识卡。</span>请用同一浏览器查看自己的标本和收藏。</p>
    </header>
    <div className="tabs" role="group" aria-label="标本册内容">
      <button aria-pressed={!isFavorites} className={!isFavorites?'active':''} onClick={()=>go('/notebook')}>
        我的观察 <span>{observations.length}</span>
      </button>
      <button aria-pressed={isFavorites} className={isFavorites?'active':''} onClick={()=>go('/notebook/favorites')}>
        收藏的知识卡 <span>{favorites.length}</span>
      </button>
    </div>
    {!isFavorites?(observations.length?<div className="obs-grid">{observations.map(o=>
      <article className="obs-item" key={o.id}>
        <ObservationCard obs={o}/>
        <button type="button" className="obs-delete" title="删除标本" aria-label={'删除标本 · '+o.name}
          onClick={()=>onDelete(o)}><Icon name="trash" size={18}/></button>
      </article>
    )}</div>:<Empty title="标本册里还没有观察照片"><p>拍下一份食材或一株植物，保存你的第一条观察。</p><a className="btn primary" href="#/capture"><Icon name="camera" size={17}/>拍照识物</a></Empty>):
      (favorites.length?<div className="plant-grid">{plants.filter(p=>favorites.includes(p.id)).map(p=><PlantCard key={p.id} plant={p} saved onSave={save}/>)}</div>:<Empty title="还没有收藏知识卡" icon="bookmark"><p>点击图鉴上的书签，就能在这里重新找到它。</p><a href="#/atlas" className="btn primary">浏览植物图鉴</a></Empty>)}
  </div>;
}
export function Gallery() {
  const [records,setRecords]=useState<Observation[]|null>(null);
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  useEffect(()=>{
    let live=true;setError('');api<Observation[]>('/api/gallery').then(data=>{if(live)setRecords(data);}).catch(e=>{if(live)setError(messageOf(e));});return()=>{live=false;};
  },[retry]);
  return <div className="collection-page gallery-page">
    <header className="page-title"><h1>班级展厅</h1><p>看看同学们在校园和餐桌上发现了哪些植物。</p></header>
    {error?<Empty title={error}><button className="btn outline" onClick={()=>setRetry(n=>n+1)}>重新加载</button></Empty>:!records?<p role="status">正在打开班级展厅…</p>:records.length?<div className="obs-grid">{records.map(o=><ObservationCard key={o.id} obs={o} publicView/>)}</div>:<Empty icon="gallery" title="展厅正在等待第一份标本"><p>在“我的标本册”打开一条观察，预览后即可分享到这里。</p><a href="#/notebook" className="btn primary">打开我的标本册</a></Empty>}
  </div>;
}
export function RecordView({obs,plants,owner,replace,notify,onDelete}:{obs:Observation;plants:Plant[];owner:boolean;replace:(obs:Observation)=>void;notify:(message:string)=>void;onDelete?:RequestDeletion}) {
  const [editing,setEditing]=useState(false);
  const [sharing,setSharing]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [copyHelp,setCopyHelp]=useState(false);
  const [slug,setSlug]=useState(obs.slug||'');
  const [name,setName]=useState(obs.name);
  const [note,setNote]=useState(obs.note);
  const plant=plants.find(p=>p.id===obs.slug);
  const sharePreview=useRef<HTMLDivElement>(null);
  const copyField=useRef<HTMLInputElement>(null);
  useLayoutEffect(()=>{
    if(sharing)sharePreview.current?.scrollIntoView({block:'nearest'});
    if(copyHelp)copyField.current?.scrollIntoView({block:'nearest'});
  },[sharing,copyHelp]);
  async function change(patch:Partial<Observation>) {
    setBusy(true);setError('');
    try {const updated=await api<Observation>('/api/observations/'+encodeURIComponent(obs.id),jsonRequest('PATCH',patch)); replace(updated);setEditing(false);setSharing(false);setCopyHelp(false);notify(patch.shared===true?'已分享到班级展厅':patch.shared===false?'已撤回分享':'观察记录已更新');}
    catch(e){setError(messageOf(e));}finally{setBusy(false);}
  }
  const url=window.location.origin+window.location.pathname+'#/shared/'+obs.id;
  async function copy() {
    try {await navigator.clipboard.writeText(url);notify('分享链接已复制');}catch{setCopyHelp(true);}
  }
  return <><Back href={owner?'#/notebook':'#/gallery'}>{owner?'我的标本册':'班级展厅'}</Back><div className="detail record"><div className="detail-photo"><img src={obs.photo_url} alt={obs.name}/></div><div className="detail-intro"><div className="kicker"><Icon name="book" size={16}/>{owner?'我的观察':'班级观察'}</div><h1>{obs.name}</h1><div className="muted date"><Icon name="calendar" size={16}/>{dateText(obs.created_at)}{owner&&(' · '+(obs.shared?'已分享':'仅自己可见'))}</div>
    {editing?<form onSubmit={e=>{e.preventDefault();void change({name:name.trim(),slug:slug||null,note:note.trim()});}}>
      <label className="field">关联课程卡<select value={slug} onChange={e=>{setSlug(e.target.value);const p=plants.find(i=>i.id===e.target.value);if(p)setName(p.name);}}><option value="">自填或待定</option>{plants.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <label className="field">标本名称<input required maxLength={80} value={name} onChange={e=>{setName(e.target.value);setSlug('');}}/></label>
      <label className="field">观察笔记<textarea rows={4} value={note} maxLength={1000} onChange={e=>setNote(e.target.value)}/></label>
      <div className="btns"><button className="btn primary" disabled={busy||!name.trim()}>保存更正</button><button className="btn outline" type="button" disabled={busy} onClick={()=>setEditing(false)}>取消</button></div>
    </form>:<><h3>观察笔记</h3><p className="note">{obs.note||'尚未填写观察笔记。'}</p>
      {plant&&<div className="result-match"><span className="kicker">课程发现 · {plant.part}</span><p>{plant.discovery}</p><a className="text-link" href={'#/plant/'+plant.id}>查看{plant.name}知识卡</a></div>}
      {owner&&<div className="btns"><button disabled={busy} className="btn outline" onClick={()=>{setName(obs.name);setNote(obs.note);setSlug(obs.slug??'');setSharing(false);setEditing(true);}}>编辑观察</button>{obs.shared?<><button className="btn primary" onClick={copy}>复制分享链接</button><button disabled={busy} className="text-link" onClick={()=>change({shared:false})}>撤回分享</button></>:<button className="btn primary" disabled={busy} onClick={()=>setSharing(true)}><Icon name="share" size={16}/>分享预览</button>}</div>}
      {sharing&&<div className="share-preview" ref={sharePreview}><h3>分享到班级展厅</h3><p>这张照片、“{obs.name}”和当前观察笔记将一同公开，持有链接的人也可查看。</p><div className="btns"><button disabled={busy} className="btn primary" onClick={()=>change({shared:true})}>确认分享</button><button disabled={busy} className="btn outline" onClick={()=>setSharing(false)}>取消</button></div></div>}
      {copyHelp&&<label className="field">长按或选中复制分享链接<input ref={copyField} readOnly value={url} onFocus={e=>e.target.select()}/></label>}
      {owner && onDelete && !sharing && <button type="button" disabled={busy} className="text-link record-delete"
        onClick={()=>onDelete(obs)}><Icon name="trash" size={17}/>删除标本</button>}
    </>}{error&&<p className="alert" role="alert">{error}</p>}</div></div></>;
}
export function SharedRecord({id,plants,notify}:{id:string;plants:Plant[];notify:(s:string)=>void}) {
  const [record,setRecord]=useState<Observation|null>(null);
  const [error,setError]=useState('');
  useEffect(()=>{let live=true;api<Observation>('/api/shared/'+encodeURIComponent(id)).then(data=>{if(live)setRecord(data);}).catch(e=>{if(live)setError(messageOf(e));});return()=>{live=false;};},[id]);
  if(error)return <Empty title={error}><a href="#/gallery" className="btn primary">返回班级展厅</a></Empty>;
  if(!record)return <p role="status">正在读取标本…</p>;
  return <RecordView obs={record} plants={plants} owner={false} replace={()=>{}} notify={notify}/>;
}
