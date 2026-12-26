import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { Plant } from './model';
import { matchesPlant } from './model';
import { Back, Empty, Icon, PlantCard, SearchBox } from './ui';

export type CollectionProps = {plants: Plant[]; favorites:string[]; save:(id:string)=>void};
export function Hero() {
  return <section className="hero">
    <div className="hero-copy">
      <div className="hero-label"><span/>食用植物观察手册</div>
      <div className="hero-celebration"><span aria-hidden="true"/>新春植物派对</div>
      <h1>舌尖上的<br/>植物学</h1>
      <p>从一份食材开始，认识餐桌上的根、茎、叶、花与果实。</p>
      <a className="btn cream" href="#/capture"><Icon name="camera"/>拍照识物</a>
    </div>
    <div className="hero-art">
      <img src="/images/holiday-watercolor/mandarin.webp" alt="枝头的橘子与剥开的橘瓣" fetchPriority="high"/>
    </div>
  </section>;
}
export const emptyFilters = {query:'', organ:'', family:'', topic:''};
type AtlasFilters = typeof emptyFilters;
type AtlasProps = CollectionProps & {filters:AtlasFilters; setFilters:(next:AtlasFilters)=>void};

function filterCards(plants:Plant[], {query,organ,family,topic}:AtlasFilters) {
  return plants.filter(p=>(!organ||p.organ===organ)&&(!family||p.family===family)
    &&(!topic||p.topics.includes(topic))&&matchesPlant(p,query));
}

type OptionsProps={label:string; value:string; options:string[]; select:(value:string)=>void};
function Options({label,value,options,select}:OptionsProps) {
  return <div className="choice-list" role="group" aria-label={label}>
    {['',...options].map(x=><button key={x} className={value===x?'chip selected':'chip'}
      aria-pressed={value===x} onClick={()=>select(x)}>{x||'全部'}</button>)}
  </div>;
}

function Dropdown({label,options,value,select,all}:OptionsProps & {all:string}) {
  return <label className="select-wrap"><select aria-label={label} value={value} onChange={e=>select(e.target.value)}>
    <option value="">{all}</option>{options.map(x=><option key={x}>{x}</option>)}
  </select><Icon name="chevron" size={16}/></label>;
}

type SheetProps=Pick<AtlasProps,'plants'|'filters'|'setFilters'> & {
  topics:string[]; families:string[]; organs:string[]; dismiss:()=>void;
};
function FilterSheet({plants,filters,setFilters,topics,families,organs,dismiss}:SheetProps) {
  const [draft,setDraft]=useState(filters);
  const dialog=useRef<HTMLDialogElement>(null);
  useLayoutEffect(()=>{
    const sheet=dialog.current!;
    sheet.showModal();
    return ()=>sheet.close();
  },[]);
  const count=filterCards(plants,draft).length;
  return <dialog ref={dialog} aria-labelledby="filter-title" className="filter-sheet" onCancel={dismiss}
      onClick={e=>{if(e.target===dialog.current)dismiss();}}>
    <div className="sheet-inner">
      <div className="sheet-heading"><h2 id="filter-title">筛选植物</h2>
        <button aria-label="关闭筛选" onClick={dismiss}><Icon name="close" size={22}/></button>
      </div>
      <div className="sheet-options">
        <h3>课程专题</h3>
        <Options label="按专题筛选" options={topics} value={draft.topic} select={topic=>setDraft({...draft,topic})}/>
        <h3>食用部位</h3>
        <Options label="按食用器官筛选" options={organs} value={draft.organ} select={organ=>setDraft({...draft,organ})}/>
        <h3>植物科名</h3>
        <Dropdown label="按科筛选" all="全部科名" options={families} value={draft.family} select={family=>setDraft({...draft,family})}/>
      </div>
      <div className="sheet-actions">
        <button className="btn outline" onClick={()=>setDraft({...emptyFilters,query:filters.query})}>重置</button>
        <button aria-live="polite" className="btn primary" onClick={()=>{setFilters(draft);dismiss();}}>查看 {count} 张知识卡</button>
      </div>
    </div>
  </dialog>;
}

export function Atlas({plants,favorites,save,filters,setFilters}:AtlasProps) {
  const {query,organ,family,topic}=filters;
  const [sheet,setSheet]=useState(false);
  const [initialReveal,setInitialReveal]=useState(false);
  const hasRevealed=useRef(false);
  const row=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    if(!plants.length||hasRevealed.current)return;
    hasRevealed.current=true;
    setInitialReveal(true);
    const timer=window.setTimeout(()=>setInitialReveal(false),700);
    return ()=>window.clearTimeout(timer);
  },[plants.length]);
  useLayoutEffect(()=>{
    const strip=row.current;
    const selected=strip?.querySelector<HTMLElement>('.selected');
    if(strip && selected && strip.scrollWidth>strip.clientWidth){
      strip.scrollLeft=selected.offsetLeft-(strip.clientWidth-selected.offsetWidth)/2;
    }
  },[organ]);
  const organs=useMemo(()=>Array.from(new Set(plants.map(p=>p.organ))),[plants]);
  const families=useMemo(()=>Array.from(new Set(plants.map(p=>p.family))).sort((a,b)=>a.localeCompare(b,'zh-CN')),[plants]);
  const topics=useMemo(()=>Array.from(new Set(plants.flatMap(p=>p.topics ?? []))),[plants]);
  const selected=[topic,family,organ].filter(Boolean);
  const active=Boolean(query.trim()||selected.length);
  const filtered=filterCards(plants,filters);
  return <section className="atlas" id="atlas"><div className="area-title">
    <div className="atlas-heading"><h2>食用植物图鉴</h2><p aria-live="polite"><span className="total-label">{active?'找到 '+filtered.length+' 张 · 共 '+plants.length+' 张':'收录 '+plants.length+' 张植物知识卡'}</span><span className="mobile-count">{filtered.length} 张</span></p></div>
    <a href="#/compare" className="quiet-btn"><Icon name="compare" size={17}/>双卡对照</a>
  </div>
    <div className="atlas-tools">
      <div className="filter-right">
        <SearchBox value={query} placeholder="植物名、别名或关键词" onChange={query=>setFilters({...filters,query})}/>
        <Dropdown label="按专题筛选" all="全部专题" options={topics} value={topic} select={topic=>setFilters({...filters,topic})}/>
        <Dropdown label="按科筛选" all="全部科名" options={families} value={family} select={family=>setFilters({...filters,family})}/>
        <button className="filter-trigger" aria-haspopup="dialog" aria-expanded={sheet} onClick={()=>setSheet(true)}>
          <Icon name="filter" size={18}/>筛选{selected.length>0&&<b>{selected.length}</b>}
        </button>
      </div>
      <div className="filters" ref={row}>
        <Options label="按食用器官筛选" options={organs} value={organ} select={organ=>setFilters({...filters,organ})}/>
      </div>
      {active&&<div className="filter-summary">
        <span>{selected.join(' · ')||'搜索结果'}</span>
        <button className="text-link filter-clear" onClick={()=>setFilters(emptyFilters)}>清除筛选</button>
      </div>}
    </div>
    {sheet&&<FilterSheet {...{plants,filters,setFilters,topics,families,organs}} dismiss={()=>setSheet(false)}/>}
    {filtered.length ? <div className="plant-grid">{filtered.map((p,index)=><PlantCard key={p.id} plant={p} saved={favorites.includes(p.id)} onSave={save} entering={initialReveal&&index<8}/>)}</div> : <Empty title="没有找到匹配的植物" icon="search"><p>试试植物的别名，或调整专题、科和食用器官。</p></Empty>}
  </section>;
}
function AtlasBack({back}:{back?:string}) {
  return <Back href={back}>{back==='#/notebook/favorites'?'返回我的收藏':'返回图鉴'}</Back>;
}
export function Detail({plant,plants,favorites,save,back}:CollectionProps & {plant:Plant;back?:string}) {
  const p=plant;
  const related=p.related.map(id=>plants.find(item=>item.id===id)).filter((x):x is Plant=>!!x);
  return <><AtlasBack back={back}/><article className="detail knowledge-card">
    <div className="detail-photo illustration"><img src={p.image} alt={p.name+'的植物学插画'}/></div>
    <div className="detail-intro"><div className="kicker"><Icon name="sprout" size={17}/>植物知识卡</div><h1>{p.name}</h1><p className="latin">{p.latin}</p>
      <dl className="traits">
        <div><dt>植物科名</dt><dd>{p.family}</dd></div>
        <div><dt>食用部位</dt><dd>{p.part}</dd></div>
        {p.aliases.length>0&&<div><dt>常用别名</dt><dd>{p.aliases.map((alias,i)=>
          <span key={alias}>{alias}{i<p.aliases.length-1?'、':''}</span>)}</dd></div>}
      </dl>
      <button className="btn primary" onClick={()=>save(p.id)} aria-pressed={favorites.includes(p.id)}><Icon name="bookmark" size={18} filled={favorites.includes(p.id)}/>{favorites.includes(p.id)?'已收藏 · 取消收藏':'收藏知识卡'}</button></div>
  </article><section className="reading"><div className="reading-main"><h2>课堂发现</h2><p className="discovery">{p.discovery}</p><p>{p.story}</p>{p.tip&&<><h3>观察提示</h3><p>{p.tip}</p></>}</div>
    <aside><div className="kicker"><Icon name="book" size={18}/>课件出处</div>
      {[p.source,...(p.additionalSources ?? [])].map(source=>
        <h3 className="citation" key={source.title}>{source.title}</h3>)}
    </aside></section>
    {related.length>0&&<section className="atlas"><div className="area-title"><h2>相关植物</h2><a className="quiet-btn" href={'#/compare/'+p.id+'/'+related[0].id}><Icon name="compare" size={17}/>并排对照</a></div><div className="plant-grid">{related.map(x=><PlantCard key={x.id} plant={x} saved={favorites.includes(x.id)} onSave={save}/>)}</div></section>}
  </>;
}
export function Compare({plants,first,second,back}:{plants:Plant[];first?:string;second?:string;back?:string}) {
  const initial=plants.find(p=>p.id===first)??plants[0];
  const alternative=plants.find(p=>p.id===(second||initial?.related[0])&&p.id!==initial?.id)??plants.find(p=>p.id!==initial?.id);
  const [left,setLeft]=useState(initial?.id??'');
  const [right,setRight]=useState(alternative?.id??'');
  const columns=[plants.find(p=>p.id===left),plants.find(p=>p.id===right)];
  return <><AtlasBack back={back}/><div className="page-title"><h1>植物双卡对照</h1><p>选择两种植物，比较它们的食用器官和课堂发现。</p></div><div className="compare-table">{columns.map((p,i)=>p&&<div className="compare-col" key={i}><label className="select-wrap"><select value={p.id} aria-label={i?'右侧植物':'左侧植物'} onChange={e=>(i?setRight:setLeft)(e.target.value)}>{plants.map(item=><option value={item.id} key={item.id} disabled={item.id===(i?left:right)}>{item.name}</option>)}</select><Icon name="chevron" size={17}/></label><img src={p.image} alt={p.name}/><h2><a href={'#/plant/'+p.id}>{p.name}</a></h2><p className="latin">{p.latin}</p><dl><dt>植物科名</dt><dd>{p.family}</dd><dt>食用部位</dt><dd>{p.part}</dd><dt>课堂发现</dt><dd>{p.discovery}</dd><dt>观察提示</dt><dd>{p.tip}</dd></dl><a href={'#/plant/'+p.id} className="btn outline">查看知识卡</a></div>)}</div></>;
}
