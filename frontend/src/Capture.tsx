import { useEffect, useRef, useState } from 'react';
import { api, go, jsonRequest, matchesPlant, messageOf } from './model';
import type { Identification, Observation, Plant } from './model';
import { Back, Icon } from './ui';
import './capture-mobile.css';

function discardPhoto(id: string) {
  if (!id) return;
  // If the tab closes offline, the server also expires abandoned uploads.
  void api('/api/photos/' + encodeURIComponent(id), { method: 'DELETE', keepalive: true }).catch(() => {});
}

function exactCard(plants: Plant[], input: string) {
  const normalize = (value: string) => value.trim().normalize('NFKC').toLowerCase();
  const key = normalize(input);
  if (!key) return '';
  // Keywords can point to several foods. Only exact names and aliases may link a card.
  const matches = plants.filter(p => [p.name, ...p.aliases].some(n => normalize(n) === key));
  return matches.length === 1 ? matches[0].id : '';
}

export function Capture({plants,onSaved,manualOnly=false}:{plants:Plant[];onSaved:(o:Observation)=>void;manualOnly?:boolean}) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState('');
  const [result, setResult] = useState<Identification | null>(null);
  const [selected, setSelected] = useState('');
  const [name, setName] = useState('');
  const [note, setNote] = useState('');
  const [pending, setPending] = useState<'auto' | 'manual' | 'save' | null>(null);
  const [photoError, setPhotoError] = useState('');
  const [saveError, setSaveError] = useState('');
  const [manual, setManual] = useState(false);
  const requestId = useRef('');
  const draft = useRef('');
  const active = useRef(true);
  const album = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const results = useRef<HTMLElement>(null);

  const busy = pending !== null;
  const matched = plants.find(p => p.id === selected);
  const group = result?.candidates.find(c => c.name === name.trim() && c.related?.length);
  const failed = result?.status === 'unavailable' || result?.status === 'error';
  const suggestions = manual && name.trim() ? plants.filter(p => matchesPlant(p, name)).slice(0, 8) : [];

  useEffect(() => {
    if (!file) return;
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  useEffect(() => {
    active.current = true;
    const leave = () => {
      active.current = false;
      discardPhoto(draft.current);
      draft.current = '';
    };
    const hide = (event: PageTransitionEvent) => { if (!event.persisted) leave(); };
    window.addEventListener('pagehide', hide);
    return () => {
      window.removeEventListener('pagehide', hide);
      leave();
    };
  }, []);

  useEffect(() => {
    if (result && window.matchMedia('(max-width:780px), (pointer:coarse) and (max-width:960px) and (max-height:540px)').matches) {
      results.current?.scrollIntoView({block: 'start'});
    }
  }, [result]);

  function pick(photo?: File) {
    if (!photo || busy) return;
    discardPhoto(draft.current);
    draft.current = '';
    requestId.current = '';
    setPreview('');
    setResult(null);
    setSelected('');
    setName('');
    setManual(false);
    setSaveError('');
    const tooLarge = photo.size > 12 * 1024 * 1024;
    setFile(tooLarge ? null : photo);
    setPhotoError(tooLarge ? '图片过大，请选择不超过 12 MB 的照片。' : '');
  }

  function choose(id: string, label: string) {
    setSelected(id);
    setName(label);
    setManual(false);
  }

  async function submitPhoto(action: 'manual' | 'auto') {
    if (!file || busy) return;
    setPending(action);
    setPhotoError('');
    setSaveError('');
    const body = new FormData();
    requestId.current ||= globalThis.crypto?.randomUUID?.() || 'photo-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2);
    body.append('mode', action);
    body.append('file', file);
    body.append('request_id', requestId.current + '-' + action);
    try {
      const data = await api<Identification>('/api/identify', {method: 'POST', body});
      if (!active.current) {
        discardPhoto(data.photo_id);
        return;
      }
      if (draft.current !== data.photo_id) discardPhoto(draft.current);
      draft.current = data.photo_id;
      requestId.current = '';
      setResult(data);
      const best = data.status === 'matched' && data.candidates[0];
      if (best) choose(best.slug ?? '', best.name);
      else if (action === 'manual') setManual(true);
    } catch (e) {
      setPhotoError(messageOf(e));
    } finally {
      setPending(null);
    }
  }

  async function save() {
    const photoId = draft.current;
    if (!photoId || busy) return;
    // A navigation during the save must not delete the photo before the server commits it.
    draft.current = '';
    setPending('save');
    setSaveError('');
    try {
      const obs = await api<Observation>('/api/observations', jsonRequest('POST', {
        photo_id: photoId, name: name.trim() || '待定植物', slug: selected || null, note: note.trim()
      }));
      onSaved(obs);
      if (active.current) go('/notebook');
    } catch (e) {
      if (!active.current) discardPhoto(photoId);
      else {
        draft.current = photoId;
        setSaveError(messageOf(e));
      }
    } finally {
      setPending(null);
    }
  }

  return <><Back/>
    <header className="page-title capture-title"><h1>拍照识物</h1>
      <p>{manualOnly?'校园版暂未开启自动识别。选图后可按名称查找植物，保存观察。':'拍下眼前的植物或食材，把这次发现收入标本册。'}</p>
    </header>
    <div className={'capture-grid' + (result ? ' has-result' : '')}>
      <section className="surface capture-photo">
        <h2>观察照片</h2>
        <div className={'upload-area' + (preview ? ' has-photo' : '')} aria-busy={pending === 'auto' || pending === 'manual'}>
          {preview ? <img src={preview} alt="本次观察上传的照片"/> :
            <>
              <Icon name="image" size={46}/><span>选择一张主体清晰的照片</span>
              <button className="capture-example" disabled={busy} aria-label="拍摄观察照片" onClick={() => camera.current?.click()}>
                <span>拍摄示例 · 主体居中，细节清晰</span>
              </button>
            </>}
        </div>
        <input className="file-input" ref={album} type="file" aria-label="从相册选图" accept="image/*"
          disabled={busy} onChange={e => {pick(e.target.files?.[0]); e.target.value = '';}}/>
        <input className="file-input" ref={camera} type="file" capture="environment" aria-label="调用相机" accept="image/*"
          disabled={busy} onChange={e => {pick(e.target.files?.[0]); e.target.value = '';}}/>
        <div className={'btns capture-pickers' + (!file ? ' initial' : '')}>
          <button className="btn outline" disabled={busy} onClick={() => camera.current?.click()}><Icon name="camera" size={18}/>拍一张</button>
          <button className="btn outline" disabled={busy} onClick={() => album.current?.click()}><Icon name="image" size={18}/>从相册选图</button>
        </div>
        {photoError && <p role="alert" className="alert">{photoError}</p>}
        {!result && <>
          {!manualOnly && <button disabled={!file || busy} className="btn primary wide" onClick={() => submitPhoto('auto')}>{pending === 'auto' ? '正在识别…' : '开始识别'}</button>}
          <button disabled={!file || busy} className={manualOnly?'btn primary wide':'text-link'} onClick={() => submitPhoto('manual')}>{pending === 'manual' ? '正在准备…' : '仅记录照片，手动填写'}</button>
        </>}
      </section>
      <section ref={results} className={'surface result' + (!result ? ' waiting' : '')} aria-live="polite">
        <h2>{result?.status === 'manual' ? '记录观察' : '观察结果'}</h2>
        {!result ? <div className="result-wait">
          <Icon name="sprout" size={40}/>
          <h3>{busy ? '正在查看照片…' : '等待一张观察照片'}</h3>
          <p>试着拍清叶片的纹路、果实的表皮或食材的切面。</p>
        </div> : <>
          {failed && <p className="alert">暂时无法识别，可以重试或手动填写名称。</p>}
          {result.status === 'unknown' && <p className="muted">还没认出照片里的植物。可以换个角度再拍，或先存为待定。</p>}
          {(failed || result.status === 'unknown') &&
            <button className="text-link" disabled={busy} onClick={() => submitPhoto('auto')}>{pending === 'auto' ? '正在识别…' : '重新识别'}</button>}
          {result.status === 'candidates' && <div className="btns">
            {result.candidates.map(c =>
              <button key={c.name} disabled={busy} aria-pressed={name === c.name} className={name === c.name ? 'chip selected' : 'chip'}
                onClick={() => choose(c.slug ?? '', c.name)}>{c.name}</button>)}
          </div>}
          {manual && <div className="manual-search">
            <label className="field">植物名称
              <input value={name} disabled={busy} maxLength={80} placeholder="输入名称或别名，留空存为待定"
                onChange={e => {setName(e.target.value); setSelected(exactCard(plants, e.target.value));}}/>
            </label>
            {suggestions.length > 0 && <div className="btns">{suggestions.map(p =>
              <button key={p.id} disabled={busy} className="chip" onClick={() => choose(p.id, p.name)}>{p.name}</button>)}</div>}
          </div>}
          {matched ? <div className="result-match">
            <img className="capture-botanical" src={matched.image} width="68" height="68" loading="lazy" alt=""/>
            <span className="kicker">{matched.family} · {matched.part}</span>
            <h3>{matched.name}</h3><p>{matched.discovery}</p>
            <a className="text-link" href={'#/plant/' + matched.id} target="_blank" rel="noreferrer">在新页读完整知识卡</a>
          </div> : group ? <div className="result-match">
            <h3>{name}</h3><p>可以保留这个名称，或对照实物选择更具体的一种。</p>
            <div className="btns">{plants.filter(p => group.related?.includes(p.id)).map(p =>
              <button className="chip" key={p.id} disabled={busy} onClick={() => choose(p.id, p.name)}>{p.name} · {p.organ}</button>)}</div>
          </div> : !manual && name && <p className="muted">标本名称 · <strong>{name}</strong></p>}
          {!manual && <button className="quiet-btn edit-name" disabled={busy} onClick={() => setManual(true)}>
            <Icon name="search" size={16}/>手动查找或更正名称
          </button>}
          <label className="field">观察笔记
            <textarea value={note} disabled={busy} onChange={e => setNote(e.target.value)} rows={3} maxLength={1000}
              placeholder="记下你看到的部位、颜色，或想继续查证的问题。"/>
          </label>
          {saveError && <p role="alert" className="alert">{saveError}</p>}
          <button className="btn primary wide" disabled={busy || !result.photo_id} onClick={save}>
            <Icon name="book" size={18}/>{pending === 'save' ? '正在保存…' : '存入我的标本册'}
          </button>
        </>}
      </section>
    </div>
  </>;
}
