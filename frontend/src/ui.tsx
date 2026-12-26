import type { ReactNode } from 'react';
import type { Plant } from './model';

const icons = {
  filter: <><path d="M3 7h3m6 0h9M3 17h9m6 0h3"/><circle cx="9" cy="7" r="3"/><circle cx="15" cy="17" r="3"/></>,
  camera: <><path d="M4 7h3l1.5-2.5h7L17 7h3a1.5 1.5 0 0 1 1.5 1.5v10A1.5 1.5 0 0 1 20 20H4a1.5 1.5 0 0 1-1.5-1.5v-10A1.5 1.5 0 0 1 4 7Z"/><circle cx="12" cy="13" r="3.5"/></>,
  book: <><path d="M3 4.5c3.4-.8 6.7-.5 9 1.6 2.3-2.1 5.6-2.4 9-1.6v14c-3.5-.8-6.6-.4-9 1.6-2.4-2-5.5-2.4-9-1.6zM12 6v14"/></>,
  leaf: <><path d="M5 19c-4-10 3-15 15-15 0 12-5 18-13 15M4 21 15 10"/></>,
  logo: <><path d="M10 22V9m0 8C4 17 2.5 13 2.5 9c5.6 0 8 3.7 7.5 8Zm0-4c5.8 0 8.5-4.3 8.5-8.3C12.6 4.7 10 8.5 10 13Zm-.2-3.5C5.7 8.3 4.9 4.6 5.5 1.9c4.7 1.6 6.3 4.7 4.3 7.6Z"/></>,
  bookmark: <path d="M6 3.5h12v17l-6-4.4-6 4.4z"/>,
  trash: <path d="M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>,
  grid: <><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></>,
  compare: <><rect x="2.5" y="5" width="8" height="14" rx="2"/><rect x="13.5" y="5" width="8" height="14" rx="2"/></>,
  search: <><circle cx="10.5" cy="10.5" r="6.3"/><path d="m15.3 15.3 5 5"/></>,
  chevron: <path d="m8 10 4 4 4-4"/>,
  back: <path d="m14 5-7 7 7 7"/>,
  image: <><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8" cy="8" r="1.5"/><path d="m3 17 5-5 3.5 3.5L15 11l6 6"/></>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
  share: <><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.5 10.5 7-4m-7 7 7 4"/></>,
  check: <path d="m4.5 12 5 5L20 6.5"/>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/></>,
  gallery: <><rect x="3" y="5" width="16" height="15" rx="2"/><path d="M7 2h13a2 2 0 0 1 2 2v12M3 16l4-4 4 4 3-3 5 4"/></>,
  sprout: <><path d="M12 21v-8c-6 0-8-4-8-8 5 0 8 2.4 8 8Zm0 1c0-6 4-9 9-9 0 6-2.8 9-9 9Z"/></>,
};
export function Icon({ name, size = 20, filled = false }: { name: keyof typeof icons; size?: number; filled?: boolean }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">{icons[name]}</svg>;
}
export function Empty({ title, children, icon = 'book' }: { title: string; children?: ReactNode; icon?: keyof typeof icons }) {
  return <div className="empty"><span className="empty-icon"><Icon name={icon} size={29}/></span><h3>{title}</h3>{children}</div>;
}
export function Back({ href = '#/atlas', children = '返回图鉴' }: { href?: string; children?: ReactNode }) {
  return <a className="back" href={href}><Icon name="back" size={15}/>{children}</a>;
}
export function PlantCard({plant, saved, onSave, entering = false}: {plant: Plant; saved: boolean; onSave: (id: string) => void; entering?: boolean}) {
  return <article className={'plant-card' + (entering ? ' entering' : '')}>
    <a href={'#/plant/' + plant.id} className="plant-link">
      <div className="plant-image"><img loading="lazy" src={plant.image} alt={plant.name}/></div>
      <div className="plant-meta">{plant.family}<span>·</span>{plant.organ}</div>
      <h3>{plant.name}</h3><p lang="la" className="latin">{plant.latin}</p>
    </a><button type="button" aria-pressed={saved} aria-label={(saved?'取消收藏':'收藏')+plant.name} className={'card-save'+(saved?' saved':'')} onClick={()=>onSave(plant.id)}><Icon name="bookmark" size={17} filled={saved}/></button>
  </article>;
}
export function SearchBox({value, onChange, placeholder='搜索植物名或别名'}: { value:string; onChange:(query:string)=>void; placeholder?:string }) {
  return <label className="searchbox"><Icon name="search" size={18}/><input type="search" aria-label={placeholder} placeholder={placeholder} value={value} onChange={event=>onChange(event.target.value)}/></label>;
}
